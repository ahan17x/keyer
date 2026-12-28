# Decision log

Append-only. One entry per decision that changes the architecture, the ISA,
the verification plan or the schedule. Newest at the bottom. Format: id,
date, who, decision, why, alternatives rejected. Entries marked OPEN are
waiting for Ahan.

## D-001 2026-10-01 Claude (Cowork session), accepted by default: Verilog-2005, Tiny Tapeout CMOS5L template unchanged

Why: the template requires a Verilog top and runs the whole flow in GitHub
Actions. Rejected: Hardcaml as the primary language (OCaml toolchain Ahan
does not know; reconsidered as a differentiator in D-016).

## D-002 2026-10-01 Claude: two barrel-interleaved hardware threads, two-stage pipeline

Thread 0 executes on even core clocks, thread 1 on odd. Every instruction
takes one slot of its thread; taken branches cost nothing; no hazards because
a thread's next fetch follows its own write-back. Why: full-duplex protocols
become two straight-line programs; a thread acts every 2 clocks, so firmware
edges dither by at most one clock. Rejected: a single thread (full duplex
needs interleaving by hand); four threads (halves the per-thread rate and
doubles edge dither; reopened in D-015).

## D-003 2026-10-01 Claude: 16-bit datapath, 16-bit instructions, eight registers per thread, register field always at bits [11:9]

Why: bytes are the common case and 16 bits hold counters and CRC-16; a fixed
register field position simplifies the decoder. Rejected: 32-bit
instructions (memory is the dominant area item).

## D-004 2026-10-01 Claude: program memory is the 256x16 IHP SRAM macro, with a flop model for simulation

Evidence: the CMOS5L liberty gives 49 um^2 per flop; a flop memory of this
size synthesised to ~275,000 um^2 (the whole usable budget), the macro is
28,127 um^2. The CMOS5L SRAM library is a symlink to the SG13G2 macros.
Confirmed by the organisers to another entrant on 2026-09-28 that macros may
go on the shuttle. Open: 256 vs 512 words (512x16 is 45,309 um^2).

## D-005 2026-10-01 Claude: SPI slave host port on ui[0..2] + uo[0], IRQ on uo[1], one clock domain

Why: five pins, every host has SPI, sampling SCK keeps one clock domain.
Rejected: parallel bus (eats pins), SCK as a clock (CDC). Consequence:
SCK <= clk/8. Note: ui[4..6]/uo[7] would match the RP2040 demo board's
hardware SPI0 pins; revisit if bit-banged host SPI proves too slow.

## D-006 2026-10-01 Claude: 24-pin flat pin space with per-pin open-drain mode on uio

In OD mode the pad is never driven high; writing 0 drives low, writing 1
releases. Proved as a formal property (formal/pins.sby).

## D-007 2026-10-01 Claude: per-thread 16-bit timer with a sticky one-bit tick; WAITT, SETT, DELAY

Why: bit edges land on timer ticks, not instruction counts. Known
limitations (see D-014): a one-bit tick loses ticks when a thread falls more
than one period behind; multi-period waits need loops; no timeouts.

## D-008 2026-10-01 Claude: per-thread inbox/outbox FIFOs, 16 x 8, blocking PUSH/POP plus non-blocking forms

## D-009 2026-10-01 Claude: RDLR/JMPR added for nested subroutines

Finding: writing the I2C firmware (byte routine calling bit routines) needed
to save the link register, and nothing could read it. Rejected: a hardware
return stack (RDLR/JMPR is cheaper and also gives computed jumps).

## D-010 2026-10-01 Claude: DJNZ added; the carry-flag hazard documented

Finding: DEC writes C and clobbered the data bit waiting for WRC in the UART
loop. DJNZ leaves flags alone and saves one slot per bit.

## D-011 2026-10-01 Claude: verification is a cycle-exact Python model run in lockstep with the RTL from reset, plus protocol models and formal proofs

The lockstep harness mirrors every host action seen at the RTL host interface
into the model in the same cycle. Weakness acknowledged: both sides were
written by the same session (see D-012).

## D-012 2026-10-02 Claude, proposed: model and RTL to be re-derived independently from the spec

The next rewrite of either side is done by a session or subagent that cannot
read the other (`.claude/agents/`). Tests may read both.

## D-013 2026-10-02 OPEN: rename the project

A friend's entry (thomasgilbert481/tt_um_loom) is also called Loom, with the
same tool names, because both were built by the same model family. Two Loom
entries from friends is a bad look. Rename before the repo goes public.

## D-014 2026-10-02 OPEN: timeouts on waits, and the timer model

Proposal A (small): a timeout bit in the spare field of WT0/WT1/WTR/WTF and
POP/PUSH, meaning "or give up when the tick is pending", with C = 1 on
timeout. Proposal B (larger): replace the sticky tick with a NOW/deadline
pair (WAITD k advances the deadline by k ticks; SETD re-anchors), which also
removes lost ticks and multi-period loops. Cost of B: about 25 flops per
thread and a comparator. Needed either way: the I2C firmware hangs forever on
a stuck SCL today.

## D-015 2026-10-02 OPEN: two threads or four

Four threads cost one more register file per pair (~256 flops) and halve the
per-thread rate (15 MIPS at 60 MHz) and double edge dither (0-3 clocks).
They allow three or four protocols at once, which fits the debugging use
case. The RTL indexes thread state by tid, so the count can be a parameter;
synthesise both before deciding.

## D-016 2026-10-02 OPEN: the differentiator

Candidates: (a) capture and replay (timestamped edge recording with
triggers, waveform playback), the logic-analyser half of Jane Street's
stated use, which no entry has; (b) stay deliberately small (routes in
minutes, every module readable); (c) a Hardcaml implementation of the core.
At least one must be chosen; a design that only repeats the parallel entry
with less verification loses.

## D-017 2026-10-02 Ahan: the project is named Keyer (closes D-013)

A telegraph keyer turns a program into precisely timed marks and spaces on a
wire, which is what this chip does; it is not a weaving metaphor and is
distinct from the sibling entry. Renamed in one commit: project name, top
module `tt_um_ahan17x_keyer`, every `loom_` module and file, the tools
(`keyer_isa.py`, `keyerasm.py`, `keyersim.py`) and their imports, tests, docs,
scripts, info.yaml, README. The ID register byte changes from 'L' (0x4C) to
'K' (0x4B). History (DECISIONS, WORKLOG entries before this date) keeps the
old names. Rejected: Baud, Morse, Edgewise, Tempo; renaming only the public
name and keeping `loom_` inside (half a rename, still looks like the sibling).

## D-018 2026-10-02 Ahan: per-thread NOW/deadline timer with timeouts on every blocking instruction (closes D-014, proposal B)

The sticky tick goes. Each thread keeps a tick period (`SETT rs`, which
restarts the timer), a tick counter NOW that advances once per period, and a
DEADLINE. `SETD k` sets DEADLINE = NOW + k; `WAITD k` blocks until NOW has
reached DEADLINE + k and then advances DEADLINE by k, so a late loop catches
up without losing ticks and a multi-period wait is one instruction. Every
blocking instruction (`WT0 WT1 WTR WTF POP PUSH`) gets a timeout variant that
also completes when the deadline is reached and reports C = 1 on timeout,
C = 0 on success. `WAITT`, `CLRT` and `BTP` are replaced (WAITD, SETD, BDR);
`RDT` reads NOW - DEADLINE; status bit 4 means "deadline reached". `DELAY` is
unchanged. Instruction count and encodings change as little as possible; the
exact cycle rules are in `docs/SEMANTICS.md`. Cost: about 32 more flops per
thread and two 16-bit adders. Why: the I2C firmware hangs forever on a stuck
SCL today, and the sticky tick loses ticks when a loop falls more than one
period behind. Rejected: proposal A (timeout bit on the sticky tick: keeps
lost ticks and multi-period loops); a separate "advance deadline" instruction
before each wait (halves the peak bit rate); deadlines in core cycles against
CYC (needs a multiply by the period).

## D-019 2026-10-02 Ahan: two threads; the thread count becomes a module parameter (closes D-015)

The ISA and firmware stay two-thread. The core takes an `NTHREADS` parameter
(default 2) so a four-thread variant can be synthesised and compared later;
no other change. Rejected: switching to four now (halves the per-thread rate,
doubles edge dither, about 256 more flops, and no firmware needs it yet).

## D-020 2026-10-02 Ahan: the differentiator is capture-and-replay plus staying small; Hardcaml is out of scope (closes D-016)

Timestamped edge recording on a pin mask into a buffer the host drains, with
a trigger condition, and playback of a recorded waveform: the logic-analyser
half of Jane Street's stated use. Designed after SEMANTICS.md exists, in a
later session, not this one. Staying small (routes in minutes, every module
readable) is the second half. Rejected: a Hardcaml port (a toolchain nobody
on the team knows; it would duplicate the core rather than add to it);
repeating the sibling entry's feature list with less verification.

## D-021 2026-10-02 Ahan: keep the current core and evolve it; no blank-page redesign

The core passes lockstep, formal and protocol tests; the timer change (D-018)
and the differentiator (D-020) are additive. Rejected: a redesign from a
blank page on the same test infrastructure (weeks of schedule for an
unproven gain, three and a half months before the deadline).

## D-022 2026-10-02 Ahan: the gds workflow hardens only on hardware changes, and a newer push cancels the run it supersedes

The trigger block of `.github/workflows/gds.yaml` (never its jobs, which
stay as the Tiny Tapeout template wrote them) gets a `paths` filter
(`src/**`, `info.yaml`, `macro/**`, the workflow file itself) plus
`workflow_dispatch`, and a top-level concurrency group per branch with
`cancel-in-progress`. Why: a hardening run takes hours of shared CI; docs and
tool commits must not start one, and two pushes in quick succession should
not harden both. Manual runs on a chosen commit use the dispatch. Rejected:
the template trigger (every push hardens); a second workflow file (the
template's jobs would still run on every push).

## D-023 2026-10-02 OPEN: the template's `test` workflow fails on a passing run

`.github/workflows/test.yaml` (Tiny Tapeout template) ends its test step with
`! grep failure results.xml`. cocotb 2 writes `failures="0"` into every
results file, so the step fails whenever the suite passes (first CI run on
GitHub, 2026-10-02: 11 of 11 tests passed, step exit code 1). The rule in
CLAUDE.md is not to edit the template's jobs, so this entry proposes the
fix and waits for Ahan: change that line to `! grep '<failure' results.xml`
(one token; the template's intent is "no <failure> element"). Alternative,
rejected: pin cocotb 1.x (the harness uses the cocotb 2 API). Meanwhile the
project's own `check` workflow (renamed from `lint`, now the full
`scripts/check_all.sh` including cocotb and formal) is the CI signal to
trust, and the `test` badge stays red until this is decided.

## D-024 2026-10-02 Claude (within the mandate of D-020 and the 25% area rule): capture entries live in the program memory; engines use only a stopped thread's fetch slots

Capture and replay (docs/CAPTURE.md) store 16-bit entries
`{delta[11:0], pins[3:0]}` in the program memory at a host-assigned base and
length, and use the memory's single port only in a cycle whose fetch would
serve a thread that is not running, with the host always first. Why: a
dedicated flop buffer of 32 entries would already take 23% of the core and
hold one I2C byte, 64 entries would exceed the 25% limit; the program
memory holds 120 entries beside the I2C firmware and 255 alone, the engines
cost about 185 flops, and a running thread's timing is never disturbed.
Four-pin groups with a watch mask, a 12-bit delta with idle entries, a
transition-into-match trigger, a two-entry write queue with a sticky
overflow flag, a two-entry prefetch with a sticky underrun flag. Rejected:
a 32- or 64-entry flop buffer (area, capacity); a second SRAM macro (fits,
but doubles the macro-flow risk before the first macro is through; kept as
a later option); stealing fetch slots from a blocked running thread (would
make firmware timing depend on the capture).

## D-025 2026-10-02 Claude (branch sram-macro, within the mandate of step 5 of Ahan's instructions; not merged): the program memory is the RM_IHPSG13_1P_256x16 macro in the flow

On branch `sram-macro` the macro is the default implementation in
`src/keyer_imem.v` (`KEYER_IMEM_FLOPS` selects the flop fallback), the macro
files are vendored in `macro/RM_IHPSG13_1P_256x16_c2_bm_bist/` (IHP Open PDK
`dev` at bf079026, Apache-2.0), and `src/config.json` gains, against the
rule of CLAUDE.md and only on this branch: a `MACROS` block (instance
`u_imem.u_sram`, FS at (12, 40)), `PDN_MACRO_CONNECTIONS`, `PDN_CFG`
(`src/pdn_cfg.tcl`), the Magic waivers `ERROR_ON_MAGIC_DRC`,
`ERROR_ON_ILLEGAL_OVERLAPS`, `MAGIC_EXT_ABSTRACT_CELLS`,
`MAGIC_MACRO_STD_CELL_SOURCE`, and the stripe keys `FP_PDN_VPITCH 67.44`,
`FP_PDN_VSPACING 3.52`, `FP_PDN_VOFFSET 26.36`. The recipe is the one that
took the parallel entry's 512 x 16 macro through hardening, precheck and
gate-level test: Thomas Gilbert's thomasgilbert481/tt_um_loom (Apache-2.0),
`docs/tt_cmos5l_facts.md` section 11 (the `MACROS` key, PDN stripes through
the macro's Metal4 power columns, the Magic waivers) and its
`src/pdn_cfg.tcl`, whose pdngen wrapper and stripe verifier are the body of
our `src/pdn_cfg.tcl` with the identifiers renamed; attribution in the file
headers of `src/pdn_cfg.tcl`, `src/config.json` and the macro's README. The
block dimensions and the routing-layer facts that sized the placement also
come from that document (docs/AREA.md, head). Nothing of its ISA, RTL,
model, firmware or text was used. Tiny Tapeout had published no macro template on
2026-10-02. The cocotb suite now simulates the vendored macro model instead
of the behavioural array, which also checks the wrapper's enable polarity.
Rejected: waiting for the official template (unknown date); a second
branch per experiment (one branch, one hardening run, then decide).

## D-026 2026-10-03 OPEN: setup timing fails at 20 ns in the slow corner (first hardening run)

Run 37073185698 (commit d979e82, program memory as flops, before capture and
replay): setup slack +11.46 ns fast, +7.09 ns typical, **-0.59 ns slow**
(1.08 V, 125 C), 12 endpoints, all bits of `u_core.regs[15]`. Critical path:
instruction register (the program memory's read-data flop) -> major-opcode
decode -> ALU and result selection -> register-file write-enable and data
distribution -> thread 1's r7; about 20.06 ns of logic and wire, with 1.6 to
2.1 ns slews on high-fanout nets driven by size-1 cells, at 66.9%
utilisation. Details in docs/AREA.md. `CLOCK_PERIOD` was not changed.
Options for Ahan:

- (a) Harden the `sram-macro` branch first (prepared, committed locally, not
  pushed: D-025). The macro removes about 300,000 um^2 of memory flops and
  muxes (utilisation falls to roughly 20%), so the decode and write-enable
  nets get short, and the path then starts at the macro's output. It is the
  intended tapeout configuration anyway; the flop memory was only ever the
  fallback. No RTL or clock change. Recommended first step.
- (b) Keep 20 ns and restructure the RTL without changing SEMANTICS:
  duplicate or pre-decode the opcode decode, cut the fanout of the register
  write enables, re-balance the ALU result mux. Cheap to try, verified by
  the lockstep suite, another three to five hours per hardening run.
- (c) Flow knobs in `src/config.json` beyond the two keys CLAUDE.md allows
  (synthesis for delay, a fanout constraint, resizer slack margins): needs
  Ahan's explicit agreement.
- (d) Relax `CLOCK_PERIOD` (22 ns = 45 MHz would cover this path): costs the
  60 MHz goal of PLAN.md and the UART/USB divisors chosen for it.
- (e) A pipeline register between decode and execute: changes the cycle
  contract (SEMANTICS section 2) and every timing test; the last resort.

## D-027 2026-10-03 Claude: the test Makefile makes cocotb 2 result files pass the Tiny Tapeout check (closes D-023 unless Ahan prefers the template edit)

The `gl_test` job runs the same `! grep failure results.xml` as the template
`test` workflow, inside Tiny Tapeout's action, which cannot be edited at
all. So instead of editing a template job (D-023), `test/Makefile` (the
project's own file) drops the `failures="0"` attribute from `results.xml`
after a run that has no `<failure>` element. A failing test still writes
`<failure>` and still fails both checks; `scripts/check_all.sh` looks for
`<failure` and the test count and is unaffected. Rejected: pinning cocotb
1.x (the harness uses the cocotb 2 API); leaving `test` and `gl_test` red.

## D-028 2026-10-03 Ahan: D-026 resolved: harden `sram-macro` now; the slow-corner miss is tracked, not blocking

Tiny Tapeout's cmos5l flow signs off timing at the typical corner only:
`TIMING_VIOLATION_CORNERS` is `*typ*` and `IHPTech.tt_corner` is
`nom_typ_1p20V_25C` on the `ihp-sg13cmos5l` branch of tt-support-tools; the
slow and fast corners are reported but never fail the flow. Source: the
parallel entry's `docs/tt_cmos5l_facts.md` (sections 1 and 12, read from the
tool source), and it agrees with our own run 37073185698, whose `gds` job
succeeded with -0.59 ns at the slow corner. So the slow corner is logged in
docs/AREA.md for every run and tracked, but it does not block a merge.

Acceptance for merging `sram-macro` into master: typical setup slack of at
least +5 ns and every sign-off check passing (DRC, LVS, antenna, precheck,
gl_test). If the slow corner still fails on the macro run, the
`decode-onehot` branch (registered one-hot thread select replicated per
consumer: register file, timers, PC/flags, pins; no change to the cycle
contract) is hardened next and both runs are reported. `CLOCK_PERIOD` stays
20 ns. Not taken: relaxing the clock; a pipeline register; flow keys beyond
the two CLAUDE.md allows.

## D-029 2026-10-04 Claude, applying Ahan's rule of D-028: `sram-macro` is merged into master; the SRAM macro is the program memory

Run 37169889955 on `sram-macro` met the acceptance rule: typical setup slack
+6.40 ns (at least +5 ns required); hold clean at all corners; routing DRC,
LVS and antenna 0; the precheck's nine checks pass, including the KLayout
SG13CMOS5L sign-off DRC over the merged GDS with the macro; `gl_test` passes
on the gate-level netlist with the vendored macro model. The two flow
waivers were checked against the run: all 29,294 Magic DRC boxes lie inside
the macro's bounding box, and the 10 illegal overlaps are the four POWER
stripes over the macro's VDD!/VDDARRAY! split band. This supersedes the
"not merged" of D-025: `src/config.json` on master now carries the MACROS,
PDN and Magic keys, the macro is the default in `src/keyer_imem.v`, and the
flop memory remains as the `KEYER_IMEM_FLOPS` fallback (FPGA, area
comparison). The slow corner (-1.94 ns, 277 endpoints, from the macro's
5.4 ns slow-corner access time) is tracked, not blocking (D-028). Because it
still failed, `decode-onehot` was hardened as well (run 37176010222: typical
+7.41 ns, slow -0.13 ns on one endpoint); merging that branch is left to
Ahan.

## D-030 2026-10-04 Ahan: `decode-onehot` is merged into master

The registered one-hot thread select (four copies, one per consumer group,
D-028) becomes the master design. Why: its core is proven equivalent to the
`sram-macro` core (776 of 776 points), the full suite is green on it, and
its hardening run 37176010222 is better at every corner (setup +11.85 /
+7.41 / -0.13 ns against +11.20 / +6.40 / -1.94 ns), takes the slow-corner
miss from 277 endpoints to one, and passed all four jobs including the
precheck. It meets the acceptance rule of D-028 (typical slack at least
+5 ns, every sign-off check passing). The remaining slow-corner endpoint
(`deadline[0][15]`, the `WAITD` update) is worked on next on its own branch.
Rejected: staying on the `sram-macro` core (1.0 ns less typical slack and
277 slow-corner endpoints for 7 flops fewer).

## D-031 2026-10-04 Ahan: mutation testing rules; the full campaign runs on GitHub, by hand

`tools/mutate.py` decides a kill only from a cocotb `results.xml` that
reports a failed test, or from a proof that reports a counterexample. A
mutant that does not compile, times out, leaves no results file or dies is an
`error`, reported separately and never counted as killed. Checks run
fastest first and stop at the first kill; each result is appended to a JSONL
file as it completes and `--resume` continues a stopped run; `--sample N
--seed S` picks a seeded subset. The full campaign (about 1,500 mutants) is
not run on the development machine: `.github/workflows/mutation.yaml`,
started by `workflow_dispatch` only, runs it in 16 shards and merges the
results. Every survivor is either a test gap (a test is written that kills
it) or listed in `tools/mutate_equivalents.md` with a reason. Added by
Claude within these rules: a k-induction proof that merely stops closing
(sby `UNKNOWN`, no counterexample from reset) is not a kill, the remaining
checks decide; a mutant no check fails is called equivalent without a
manual entry only when Yosys proves every output and register input equal
to the original's. Why: the first version judged from process exit and log
text and ran everything locally, which made a killed simulator look like a
killed mutant and took the machine for hours. Rejected: counting lint
warnings or timeouts as kills; a full local campaign.

## D-032 2026-10-04 Claude (within Ahan's instruction for the FPGA build): the behavioural memory holds its read data in a write cycle; Alhambra II pin map

`KEYER_IMEM_FLOPS` path of `src/keyer_imem.v`: `rdata` no longer loads in a
write cycle (`if (we) ... else rdata_q <= mem[addr]`), exactly as the macro
path behaves (`A_REN = ~we`). Why: reading and writing one address in the
same cycle forced Yosys to wrap the iCE40 block RAM in 42 flops and 29 LUTs
of read-during-write emulation; gated, the memory is one SB_RAM40_4K and one
LUT. The read data of a write cycle is never used (SEMANTICS 2.1: the fetch
after any memory access is invalid; the host and the replay engine take
read data only after a read request), so SEMANTICS is unchanged and the
lockstep suite passes on this path. Board choices (`fpga/alhambra2/`): the
board's 12 MHz oscillator is the core clock, no PLL; host SPI on the
Arduino SPI positions (D13 SCK, D11 MOSI, D12 MISO, D10 CS_n); `uio` on
D0-D7; reset is a power-on counter plus DD5 (pulled up, low resets), not a
push button, because the buttons' polarity is unverified; IRQ on an LED
only; `ui[7]`/`uo[7]` on the USB serial port. Rejected: a separate FPGA
memory module (two descriptions of one memory); a PLL to 48 MHz (not needed
for bring-up; the build reaches about 40 MHz).

## D-033 2026-10-04 OPEN: SEMANTICS does not say what MISO does while CS_n is high

Mutation testing left a survivor that is not equivalent: the host's `miso`
register resetting to 1 instead of 0 while no transaction is active
(`host-de4cf058`). The RTL drives MISO (`uo[0]`) low whenever CS_n is high;
SEMANTICS 10.1 and 3.1 do not state it, and no test looked. Proposal for
Ahan: add to SEMANTICS 10.1 "MISO is 0 while CS_n is high (as seen through
the synchroniser) and after reset". Why: it is what the RTL does, it is
visible at a pad, and a defined idle level lets a board share or probe the
line. `test_miso_is_low_outside_a_transaction` (test/test_corners.py)
already checks the current behaviour and kills the mutant; nothing in the
RTL or the model changes either way. Alternative: declare the idle level
undefined and list the mutant as equivalent (then the test goes).

## D-033 (resolved) 2026-10-04 Ahan: MISO is 0 while CS_n is high

The proposal of the OPEN entry above is taken: SEMANTICS 10.1 now states
that MISO is 0 while CS_n is high (as seen through the synchroniser) and
after reset, and `test_miso_is_low_outside_a_transaction` stays as the test
of that sentence. Nothing changes in the RTL or the model (the model does
not drive the host pads). Rejected: declaring the idle level undefined and
listing mutant `host-de4cf058` as equivalent.

## D-034 2026-10-04 Ahan: `waitd-csa` is merged into master

The carry-save `WAITD` completion test becomes the master design. Why: its
core is proven equivalent to the previous master core (533 of 533 points,
`formal/equiv_core.sh`), the full suite is green on it, and its hardening
run 37247680638 meets setup at all three corners (+12.33 / +8.12 / +0.76 ns)
for 184 cells more, which removes the last slow-corner endpoint tracked
since D-026. It also brings formal properties T9 and P8 and check scripts
that fail on a failed proof (BUGS 19). Rejected: staying on the one-hot
master (-0.13 ns at the slow corner on `deadline[0][15]`).

## D-035 2026-10-04 Ahan: no hardware bring-up in this project

No board bring-up is planned. The Alhambra II build (`fpga/alhambra2/`) is
kept as a synthesis and post-synthesis-simulation result only: it shows the
design maps to an FPGA with the behavioural memory and that the pads-only
tests pass on that netlist; it has not been programmed into a board and
the documentation says so. The bring-up task is removed from HANDOFF.
Consequence for verification: no firmware runs against a real device, so
every protocol claim rests on the protocol models (docs/VERIFICATION.md).
Rejected: keeping bring-up as an open task nobody will do.

## D-036 2026-10-04 Claude (within Ahan's instruction for the serializer step): one shared serializer engine, clocked by the owner's timer; ISA version 3

SEMANTICS was silent on bit-level hardware; section 15 (version 0.4) and
`docs/SERIALIZER.md` now define it. The choices:

- **One engine shared by both threads**, half duplex: about 130 flops,
  estimated 12,000 to 13,000 um^2 (utilisation about 26.5%; two engines
  about 28.5%, so area would allow either). Shared because each engine adds
  a source to the register write-data selection, the path with +0.76 ns at
  the slow corner, and because neither USB nor 10BASE-T transmit uses two
  coded lines. Rejected: per-thread engines; full duplex.
- **The symbol period is the owning thread's timer period** (`SERCFG`
  names the owner): the transmitter advances on that timer's ticks, the
  receiver's counter reloads from the same `period`. Rejected: a private
  divider register.
- **Clocks: 48 MHz for USB low speed** (`period` 32) **and 40 MHz for
  10BASE-T** (`period` 2 per half-bit). Manchester half-bits are 2.5 cycles
  at 50 MHz and USB bits 33.3; 60 MHz divides both but is not signed off
  (20 ns stays the constraint, clean at the slow corner). Both clocks are
  below 50 MHz, so the hardened design covers them; the demo board's clock
  is programmable.
- **Encoding** (`tools/keyer_isa.py`, ISA version 3, the ID register's
  second byte): XFER sub-opcode 15 with a 4-bit function field in the
  formerly unused low bits (`SERCFG SERTX SERTXC SERRX SERST SERWT`, timeout
  forms through the existing T bit), and MISC sub-opcodes 10 and 11
  (`SERI n`, `SERIC n`: a byte from the instruction word, so constant
  tables cost one word per byte in a 256-word memory).
- **A frame ends by underrun** (holding register empty at a byte boundary);
  the engine appends the CRC of the marked bytes and the end of packet.
  **CRC-5 is receive-only.** The engine writes the pin registers through
  the pin unit after the replay engine and before a host PINMODE write, and
  respects open-drain mode.
- No host register: the engine is firmware's; the lockstep harness reads
  its registers by name (SEMANTICS 13).

## D-037 2026-10-05 Claude, applying Ahan's rule for step 4: `serializer` is merged into master

Ahan's condition was: merge if timing is clean at all corners and
utilisation is under 40%. Run 37266431182 on the branch: setup +12.53 /
+8.41 / +1.37 ns (fast / typical / slow), no violating endpoint, hold clean,
utilisation 27.0%, routing DRC, LVS and antenna 0, precheck 9 of 9,
`gl_test` passing. The branch's full check suite is green (406 pytest, 52
cocotb with every serializer register compared in lockstep, the unit bench,
five formal groups). Master now carries the serializer engine (D-036), ISA
version 3, `fw/usb_ls_device.s` and `fw/eth_10bt_tx.s`. The estimate of
D-036 was low: the engine costs 20,113 um^2 in layout, not 12,000 to
13,000. Rejected: nothing; the rule was met.

## D-038 2026-10-05 OPEN: four things SEMANTICS does not say about the host interface (nine surviving mutants)

The full mutation campaign left nine mutants that change behaviour at a pad
or in a host read which SEMANTICS does not define. No test was written for
them, because a test would invent the rule. For Ahan, one at a time, with
the recommendation first:

1. **MISO during the command byte and during the data bytes of a write**
   (`host-931f4e64`, `host-2b5da9fb`, `host-160d459e`, `host-4bbc0a41`).
   The RTL drives 0. Recommended: add to 10.1 "MISO is 0 except while a
   read data byte is shifted out"; one short pads-only test then kills all
   four. Alternative: leave it undefined and list the four as equivalent.
2. **A transaction in progress when reset is released** (`host-6c196bbf`:
   the input synchronisers not reset; it also decides the documented
   equivalent `host-c6659575`). Recommended: add to 10.1 the constraint
   "CS_n is high from two cycles before `rst_n` rises"; both are then
   equivalent, with that reason. Alternative: define the behaviour (the
   interface ignores everything until CS_n has been seen high) and test it.
3. **The fourth byte of a PINS read** (`host-b6056c12`). 10.4 says reads
   past the listed bytes follow the pattern modulo its period, but PINS has
   three bytes and the index wraps at four; the RTL returns 0. Recommended:
   say so in 10.4 ("PINS: a fourth byte of 0, then the pattern repeats")
   and extend the read-back test.
4. **IMEM_DATA read while a thread runs, before any read with both
   threads stopped** (`host-07c66559`, `host-5fe456e3`, `host-38125bb3`).
   10.4 says "stale data"; after reset the RTL returns 0. Recommended:
   keep "stale" as unspecified and list the three as equivalent (a host
   must not read the memory while a thread runs anyway). Alternative: state
   that the read-data register resets to 0 and test it.

Also for Ahan, raised by this session's agents and not decided here: the
lockstep harness compares the executing word against the model's memory
after the step, which is wrong in the cycle the capture engine overwrites
that word (BUGS 45; `test_mut_core.py` works around it in a subclass
because the agent's edit of `test/keyer_tb.py` was refused by the
permission system and the coordinating session did not make it on the
agent's behalf); and three serializer points (spec-questions R24, R25 and
the J precondition of 15.3): an unread byte or frame end is dropped at the
next frame start without a flag, a transmitter start abandons a frame being
received without a flag, and a frame after an aborted one may start from K.

## D-038 (resolved) 2026-10-05 Ahan: the four host-interface questions

1. **MISO is 0 at all times except while a read data byte is being shifted
   out** (SEMANTICS 10.1): after reset, while CS_n is high, during every
   command byte and during the whole of a write. Rejected: leaving the
   level undefined and listing the four mutants as equivalent.
2. **No transaction is in progress when reset is released**: CS_n must be
   high from two cycles before `rst_n` rises (SEMANTICS 10.1), and
   `tools/keyerhost.py` enforces it in every transport. Rejected: defining
   the behaviour of a transaction that straddles the release.
3. **The fourth byte of a PINS read is 0**, then the pattern repeats
   (SEMANTICS 10.4).
4. **IMEM_DATA read while a thread runs stays unspecified**; the three
   mutants are listed as equivalent. Rejected: stating that the read-data
   register resets to 0.

Also decided: the lockstep harness is fixed (BUGS 45) and the workaround
leaves `test/test_mut_core.py`. The three serializer points are D-039.

## D-039 2026-10-05 Ahan: serializer: a sticky overrun bit, abort returns the pair to idle, a transmitter start abandons a receive

Ahan's decisions, and the cycle-exact form Claude gave them in SEMANTICS
0.5 section 15:

- **A sticky receive-overrun bit in the status word.** New register
  `rx_drop`, status bit 10. Set when a frame start discards a byte or a
  frame end of an earlier frame that firmware has not taken (a `SERRX`
  completing in that very cycle takes its item, which is then not
  dropped); cleared when the status word is read (`SERST`, or `SERRX` /
  `SERRXT` returning the status word) and by `SERCFG`; if set and read
  coincide the set wins, so no event is lost. It replaces "discarded
  without a flag" (spec-questions R24). `rx_ovr` keeps its meaning (a byte
  lost inside a frame, cleared by the next frame start).
- **Abort returns the line to idle within one bit period, and every frame
  starts from idle.** A `SERCFG` that commits while the transmitter is not
  IDLE is an abort and writes the idle state of the old configuration's
  pair in that cycle: NRZI, both pins released with J in the output
  registers; Manchester, both pins driven low. That is exactly what each
  mode's tail leaves, so the coder's assumption (a frame is coded from J)
  now holds after reset, after a tail and after an abort. Why released
  rather than J driven in NRZI mode: a USB device aborts when the host
  takes the bus (a reset is SE0 driven by the host), and a driven J would
  fight it; the pull-up restores J. Rejected: the start tick driving J for
  one symbol (changes every frame on the wire and the 10BASE-T preamble
  timing); the abort running the whole tail (an aborted frame would end in
  a valid end of packet, and it takes four symbol periods).
- **A receive in progress is abandoned when the transmitter starts**, with
  no `rx_end`, verdict or flag (kept from R25; SEMANTICS 15.4 says so).

The encoding does not change, so the ISA version stays 3. The model and
the RTL are updated independently from SEMANTICS (subagents).


## D-040 2026-10-05 OPEN: moving the program memory to 512 words (not implemented; for Ahan)

The question left open since D-004. Nothing below is implemented.

**Why one would.** `fw/usb_ls_device.s` uses 253 of 256 words; the next
largest program uses 117. A capture buffer lives in program memory (120
entries next to a small program), and two threads share the 256 words.
512 words would let the USB device grow (string descriptors, a HID report
endpoint), or run a second protocol or a capture beside it.

**What changes in the ISA** (it would be ISA version 4, SEMANTICS 0.6):

- `PC[t]` and `LR[t]` grow from 8 to 9 bits; "every address is taken mod
  256" (2.4) becomes mod 512. The reset vector stays 0 for both threads.
- `JMP` and `CALL` keep their encoding: the field is already 11 bits and
  the machine would use the low 9 instead of the low 8. Relative branches
  (`Bcc` +-128, `BP0/BP1` +-32, `DJNZ` +-16) are unchanged.
- `JMPR` and `RET` take 9 bits of the register or `LR`; `RDLR` returns 9.
- `LDI rd, label` no longer reaches every label: a label at or above 256
  needs `LDW` (two words). `usb_ls_device.s` loads handler addresses with
  `LDI`; they would stay in the low half or cost a word each.
- Capture and replay: `cap_base` and `rep_base` are 8 bits and the write
  and fetch addresses wrap mod 256. Either the buffers stay in the low 256
  words (no change), or base gets a ninth bit from the unused bit 3 of
  CAP_CFG byte 0 and of REP_CFG.

**Host register map.** PC0, PC1 and IMEM_ADDR are already two-byte
registers whose second byte is ignored on write and reads 0: bit 0 of that
byte becomes address bit 8, so existing host code that writes 0 there keeps
working. The IMEM_DATA auto-increment becomes 9 bits. `tools/keyerhost.py`
(`load_program`, `read_program`), the assembler's image size, the golden
model's memory, the lockstep harness's address masks and the 256-word load
of the tests all change; the ID register reads version 4.

**config.json and PDN.** `MACROS` names the other macro
(`RM_IHPSG13_1P_512x16_c2_bm_bist`: gds, lef, three libs, blackbox,
spice), `PDN_MACRO_CONNECTIONS` keeps its two lines. The macro has the same
width (236.8 um) and the same Metal4 power columns as ours, which is why
`src/pdn_cfg.tcl` and the `FP_PDN_V*` keys were taken from the parallel
entry's 512 x 16 recipe (thomasgilbert481/tt_um_loom, Apache-2.0, D-025) in
the first place: they stay as they are, the
stripe verifier in `pdn_cfg.tcl` checks it at run time. Placement
`[12, 40]` still fits: the macro is 191.34 um tall instead of 118.78 (die
710.64). These edits to `config.json` are outside the two keys CLAUDE.md
allows, so they would ride on this decision.

**The macro, from the PDK** (IHP-Open-PDK `dev` at bf079026, the commit our
macro was vendored from; `.lib` and `.lef` of both):

| | 256 x 16 (now) | 512 x 16 | difference |
|---|---|---|---|
| Size | 236.8 x 118.78 um | 236.8 x 191.34 um | +72.56 um height |
| Area | 28,127 um^2 | 45,309 um^2 | +17,182 um^2 |
| Clock to data out, slow 1.08 V 125 C | 4.99 to 5.13 ns | 6.25 to 6.39 ns | **+1.26 ns** |
| Clock to data out, typical | 2.98 to 3.06 ns | 3.73 to 3.82 ns | +0.76 ns |
| Clock to data out, fast | 1.83 to 1.89 ns | 2.29 to 2.35 ns | +0.46 ns |
| Address setup, slow / typ / fast | 0.74 / 0.42 / 0.24 ns | the same | 0 |

Utilisation would go from 27.0% to about 28.9% (17,182 um^2 of a
902,417 um^2 core, plus a handful of flops): area is not the question.

**Timing.** In master run 37286790227 the twelve worst slow-corner paths
all start at the macro's data output (instruction word into decode; the
worst has 5.29 ns in the macro and ends with +1.37 ns). The 512-word
macro adds 1.26 ns to every one of them before anything else changes:
expected slow-corner slack about **+0.1 ns**, less whatever the ninth
address bit, the taller macro's longer routes and D-039's logic cost, and
runs of the same RTL have differed by more than that (+0.76 to +1.37 ns
across the last three designs). Typical would go from +8.41 to about
+7.65 ns, fast from +12.53 to about +12.1 ns. So the design would still
sign off at the typical corner (D-028), but "clean at all corners", the
merge rule since D-037 and the reason for the carry-save `WAITD` (D-034),
would probably be lost or be a matter of placement luck.

**Verification cost.** A SEMANTICS change on both independent sides, the
host tests, the formal core proof (PC width), the FPGA build (a second
block RAM), a full mutation campaign and a hardening run: about what the
serializer step cost, without a new feature to show for it.

**Recommendation: no.** It spends essentially the whole slow-corner margin
(1.26 of 1.37 ns), on the one path every worst endpoint shares, to buy
memory that a single program is close to needing and none needs today. The
case changes if a firmware goal that does not fit 256 words is put on the
plan (a USB HID device with strings is the likely one) and Ahan accepts
either typical-only sign-off or a slower clock for it; the entry above is
then the work list, and a branch hardening run before any merge is the
first step. Alternatives if only a little room is wanted: shorter
descriptor tables in `usb_ls_device.s`, or the capture buffer's ninth bit
without the larger memory (no gain).

## D-041 2026-10-05 Claude (within Ahan's instruction for the slew step: a config.json change is allowed with a DECISIONS entry): `DESIGN_REPAIR_MAX_SLEW_PCT` 20 -> 50

The 13 max-slew entries of runs 37266431182 and 37286790227 are 13 pins on
two nets at the slow corner only, both in our logic (docs/AREA.md, run
37286790227): the `SERCFG` commit strobe from the core's decode to the
serializer (7 loads, 3.62 ns against a limit of 2.51) and inbox 1's
pointer comparison (4 loads, 2.57 ns). They are real violations of the
library's `max_transition` at that corner; the flow reports them and does
not fail, and the sign-off corner (typical, D-028) has none.

The fix is one key in `src/config.json`: `DESIGN_REPAIR_MAX_SLEW_PCT`
from its default 20 to 50. Why this and not the RTL, which Ahan prefers:

- Fanout is not the cause. The nets have 7 and 4 loads. Each is driven by
  a `nor4_1`, the weakest four-input gate, over a long route, and the flow
  repairs slew once, after global placement, at the typical corner, to 80%
  of the limit. A net it leaves at 2.0 ns there is at about 3.6 ns at the
  slow corner (the cells are 1.7 to 1.8 times slower), which is exactly
  the worst value seen. Earlier runs of other designs had 33, 14 and 0
  such pins: which nets land above the limit is placement luck.
- Duplicating a combinational net in RTL does not survive synthesis (Yosys
  merges identical cells and ABC restructures the cone), and the next
  placement would put other nets over the limit. Registering the strobe
  would change SEMANTICS 15.2.
- A margin of 50% holds every net to about 1.25 ns at the typical corner
  and about 2.2 ns at the slow one, under the limit with room for the
  difference between estimated and routed wires. Cost: more repair
  buffers; the run says how many.

This goes beyond the two keys CLAUDE.md lets a session edit
(`CLOCK_PERIOD`, `PL_TARGET_DENSITY_PCT`); it rests on Ahan's instruction
of 2026-10-05 for this step. Rejected: `MAX_TRANSITION_CONSTRAINT` (it
would also lower the limit the slow-corner check reports against, turning
compliant nets into reported ones); `RSZ_CORNERS` set to the slow corner
(it would also move hold repair away from the fast corner, where hold is
tightest: +0.075 ns); leaving it (the slow-corner timing of two paths
stays extrapolated). Confirmed or not by the branch run of `d039`
(docs/AREA.md).


## D-042 2026-10-05 Claude, applying Ahan's rule for step 6: `d039` is merged into master

The rule: merge if timing is clean at all corners and utilisation is under
40%. Run 37339746749 on the branch: setup +12.39 / +8.25 / +0.99 ns (fast /
typical / slow), no violating endpoint, hold clean, utilisation 27.1%,
routing DRC, LVS and antenna 0, no max-slew entry, precheck 9 of 9,
`gl_test` passing; the full check suite is green on the branch and the
mutation campaign on the same commit has no survivor. Master now carries
D-039 (model and RTL) and the slew margin of D-041. Not clean in the
reports and left for Ahan: one max-cap entry on the macro's `A_DOUT[7]`
(docs/AREA.md). Rejected: nothing; the rule was met.

## D-040 (resolved) 2026-10-06 Ahan: no, the program memory stays at 256 words

Ahan's answer to the OPEN entry: no, for the reason it gives. The 512 x 16
macro adds 1.26 ns of clock-to-output at the slow corner on the path that
every worst endpoint shares, which is nearly the whole of the margin there
(+0.99 ns in the last two runs), to buy memory that one program is close to
needing and none needs today. The OPEN entry stays as the work list should a
firmware goal that does not fit 256 words ever be put on the plan. Rejected:
the move, in either form (base registers with a ninth bit, or the buffers in
the low half).

## D-043 2026-10-06 Ahan (value chosen by Claude within Ahan's instruction): `DESIGN_REPAIR_MAX_CAP_PCT` 20 -> 30 on branch `d043`, to clear the max-cap entry on the macro's `A_DOUT[7]`

Runs 37339746749 and 37363511492 report one max-capacitance entry at all
three corners: the macro's output pin `A_DOUT[7]` drives 68.4 to 68.7 fF
against the 64 fF its library allows (7% over). The flow reports it and does
not fail; the pin's delay in the slow-corner timing is extrapolated beyond
the macro's characterised load. Ahan's instruction: `DESIGN_REPAIR_MAX_CAP_PCT`
may be raised in `src/config.json`; use the smallest value that gives 0
max-cap on the next hardening run; if it does not work, revert and record
that. The mechanism is D-041's: the flow repairs capacitance once, after
global placement, at the typical corner, to (100 - PCT)% of each pin's
limit, with estimated wires. At the default 20 the target was 51.2 fF and
the routed net came out at 68.4 fF, 1.34 times the target (routing added
the difference; which pins land over the limit is placement luck, as for
the slews: earlier runs had 1, 5 and 0 such entries). The smallest margin
that puts the same ratio under the limit is 64 / 1.34 = 47.8 fF, that is
25.4%; 25 would land on the limit, so **30** (target 44.8 fF, expected
about 60 fF, 6% under). The change rides on branch `d043` (config.json is
under `src/`, so the push hardens it) and is merged by the rule of D-037 if
the run is clean at all corners, under 40% utilisation and has 0 max-cap;
otherwise the key goes back to 20 and this entry records it. Rejected:
`MAX_CAPACITANCE_CONSTRAINT` (a global limit that would also move the
reported figures); an RTL change (the net is the macro's data output into
the instruction register, nothing to restructure); leaving it (reported at
every corner, and the one remaining entry in the sign-off checks).

## D-044 2026-10-06 Claude, applying Ahan's rule for step 6: `d043` is merged into master

The rule: merge if timing is clean at all corners and utilisation is under
40%; D-043 added 0 max-cap. Run 37534398328 on the branch: setup +12.43 /
+8.24 / +1.09 ns (fast / typical / slow), no violating endpoint, hold clean,
utilisation 27.2%, routing DRC, LVS and antenna 0, 0 max-slew, 0 max-cap,
precheck 9 of 9, `gl_test` passing. The value 30 of D-043 stands (the
smallest tried; nothing says 25 would have failed, and a second run to
find out is not worth two hours of the runner). Master now carries the
capacitance repair margin; the master run that the merge starts should
equal 37534398328 and is logged by the next session. Rejected: nothing;
the rule was met.

## D-045 2026-11-12 OPEN: the tile size, now that the competition allows and asks for 8x4 (not implemented; for Ahan)

**What changed outside.** The Jane Street post was updated on 2026-11-09
(docs/FACTS.md C3, fetched 2026-11-12): "8x4 tiles are now confirmed for
the March 2027 shuttle", "The maximum area is 8x4 tiles per design", and,
in the paragraph on the template, "Set the tile size in info.yaml to 8x4."
This project was planned and hardened at 6x4 (`info.yaml`, PLAN.md,
CLAUDE.md, README, SUBMISSION.md); the design fills 27.2% of it.

**What is not clear from the post.** Whether a smaller block than the
maximum is acceptable as an entry, or whether every entry is expected in an
8x4 slot. "Maximum" reads as the first; "Set the tile size … to 8x4" reads
as the second.

**Options.**

1. Stay at 6x4 and ask the organisers (asic-competition@janestreet.com)
   whether a smaller block is fine. No run, no risk; the answer may still
   send us to 8x4, later.
2. Move to 8x4: `info.yaml` `tiles: "8x4"` and nothing else. The block
   becomes 1724.16 x 710.64 um (FACTS T2), utilisation falls to about 20%,
   the macro's placement `[12, 40]` in `src/config.json` is still inside
   the block and both branches of the flow carry `tt_block_8x4_pgvdd.def`.
   Costs: one hardening run on a branch (about 2.5 h on the runner), merged
   only by the D-037 rule; the pins move, so timing to the pads changes and
   the slow corner's +1.09 ns is not guaranteed; every "6x4" and every
   utilisation figure in the docs changes.
3. Move to 8x4 and spend the area (512 words, D-040; a third thread). Not
   proposed: D-040 was decided on its merits and the schedule has no room
   for new architecture.

**Recommendation.** Send the question (option 1's e-mail) now and, without
waiting, harden 8x4 on a branch `tiles-8x4` so that either answer is ready
before the freeze week of 2026-12-07: merge it if the organisers want 8x4
and the run meets the D-037 rule; drop it if they say a smaller block is
welcome. Do it after D-046, so that the two changes are measured one at a
time.

## D-046 2026-11-12 OPEN: follow the template to `tt-gds-action@ttihp27a` (not implemented; for Ahan)

**What changed outside.** The Tiny Tapeout IHP template's `main` branch
now targets CMOS5L and its `gds` workflow uses
`TinyTapeout/tt-gds-action@ttihp27a` for all four jobs (FACTS T11; template
commit 4b1204a of 2026-10-28; the post: "Its main branch now targets
CMOS5L, so you no longer need the cmos5l branch"). This repository's
`.github/workflows/gds.yaml` has the jobs of the template's `cmos5l` branch
as of September, on `@ihp-cmos5l` (a branch that still exists, last commit
2026-09-14). Differences read from the two `action.yml` files: LibreLane
3.1.0.dev3 becomes 3.1.0.dev4; the PDK is installed by the support tools
instead of the action's own script; the support tools come from `main`
instead of the `ihp-sg13cmos5l` branch, whose precheck has a tenth check on
this technology, "Verilog syntax check" (FACTS T6).

**Why it matters.** The entry must show "a passing GDS/precheck from the
Tiny Tapeout flow", and the flow of the shuttle is `ttihp27a`. The post
allows "small non-functional fixes, like re-hardening for a newer flow"
after the deadline, so staying is not fatal; but a result on the old flow
says less, and a surprise (a new precheck failing, a placement that moves
the slow corner) is cheaper to meet in November than in January.

**Options.**

1. Stay on `@ihp-cmos5l` until someone asks. Nothing to do; the risk above.
2. Replace the four `uses:` lines with the template's (`@ttihp27a`), keep
   our trigger block (D-022), on a branch `flow-ttihp27a`; harden; merge by
   the D-037 rule (setup met at all corners, under 40%, precheck all
   passing, `gl_test` passing) and log the run in AREA.md next to
   37549369058 so the flow's effect on the numbers is on record. CLAUDE.md's
   rule against editing the template's jobs is kept in spirit: the jobs
   stay the template's, of a newer date.

**Recommendation.** Option 2, now, before any other change under `src/`:
it is the base every later run (D-045 included) should be measured on.
`test/Makefile` and the `test` and `docs` workflows should be compared with
the template's in the same step, without touching `src/config.json`.


## D-046 (resolved) 2026-11-12 Ahan: yes, on a branch

Ahan's answer to the OPEN entry: option 2. Branch `flow-ttihp27a`, cut from
`origin/master` (0f9faaa, the commit of run 37549369058, so the run on the
branch differs from that run in the flow only). The template and the action
were fetched again before the change (template `main` still 4b1204a of
2026-10-28; `tt-gds-action` tag `ttihp27a`). What the comparison with the
template gave, all of it taken on the branch and nothing else:

- `gds.yaml`: the four `uses:` lines `@ihp-cmos5l` -> `@ttihp27a`. The jobs
  are otherwise the template's line for line; our trigger and concurrency
  block (D-022) stays.
- `docs.yaml`, `fpga.yaml`: one `uses:` line each, the same change of tag.
- `test.yaml`: the template now ends the run with
  `python -m cocotb_tools.check_results results.xml` where it had
  `! grep failure results.xml` (the check D-023 and D-027 worked around in
  `test/Makefile`). Taken; the Makefile's step that drops `failures="0"`
  stays, because it is harmless to the new check (tried on a results file
  of this repo: exit 0) and `gl_test` falls back to a grep on cocotb 1.
- `test/Makefile`: the template now takes the PDK name from `$(PDK)` and
  includes `*_udp.v` by wildcard; ours names `ihp-sg13cmos5l` and the same
  three files outright. No change. `src/config.json`: not touched.

Merge rule (D-037): setup met at all corners, utilisation under 40%,
precheck with every check passing (ten on this flow, FACTS T6), `gl_test`
passing; the run is logged in AREA.md next to 37549369058. Rejected:
option 1 (stay on `@ihp-cmos5l`), for the reason the OPEN entry gives.

## D-047 2026-11-12 OPEN: CS_n rising right after the last SCK edge loses the high byte of a memory write (not implemented; for Ahan)

**What was found.** BUGS 56. Let e be the cycle of the pad rising edge of
the eighth SCK pulse of a data byte. If CS_n rises on the pad

- in cycle e or earlier: the RTL drops the byte (the interface sees CS_n
  high no later than it sees the edge);
- in cycle e + 1: the byte completes in e + 3, but an IMEM_DATA pair is
  written as `{0x00, lo}`: the high byte is lost, silently;
- in cycle e + 2 or later: everything is as SEMANTICS says.

Replayed on the RTL with lo = 0x01, hi = 0xFF: no write, 0x0001, 0xFF01,
0xFF01 for e, e + 1, e + 2, e + 3. Only the IMEM_DATA write is affected.
The golden model has no SPI timing (host actions are calls), so lockstep
cannot see it.

**Why it is a spec question.** SEMANTICS 10.1 constrains the SCK
half-period, SCK at the fall of CS_n, the gap between transactions and
CS_n around reset, and says "Outside these constraints the behaviour is
undefined". It says nothing about when CS_n may rise. 10.2 says the byte is
complete in e + 3 and 10.3 that the pair is written `{hi, lo}`. So as
written the first two cases are inside the contract and the RTL breaks it.
No test, driver or board transport produces them: `tools/keyerhost.py`
lowers SCK and waits half a period before raising CS_n, and a mode 0
master has SCK low at both ends of a transaction.

**Options.**

1. Constrain the host in 10.1: "SCK must be low when CS_n falls and when it
   rises". With the half-period rule CS_n then rises at least four cycles
   after any rising edge. No RTL change, no hardening run. The
   reset-sequence miter gets the same assumption, the driver's docstring
   and the datasheet's host timing say it, and mutant `host-37c45961`
   goes back to a reason that is true.
2. Keep 10.1 and change the RTL: `imem_wdata = {wdata_q, imem_lo}` (the
   register the other two-byte writes already use) makes case e + 1 right;
   10.2 must then also say that a byte whose eighth edge comes in the cycle
   CS_n rises, or after, is not received. One line under `src/`: the `rtl`
   subagent, a hardening run on a branch, the D-037 rule, and the
   `keyer_host.v` shard of the mutation campaign again.
3. Both: the constraint in the contract and the one-line change as margin.

**Recommendation.** Option 1. The contract needs a sentence about the rise
of CS_n in every case (option 2 needs one too, for case e), the sentence
that every mode 0 master already obeys is the simplest, and it costs no
silicon change six weeks before the freeze. Option 3's one line can ride
on the next change that touches `keyer_host.v` for another reason, if
there is one; it is not worth a hardening run of its own.

## D-048 2026-11-12 OPEN: the `ttihp27a` flow misses the slow corner by 1.61 ns (not implemented; for Ahan)

**What happened.** The first run on the new flow (D-046), 43211201559, on
the RTL and `config.json` of master, failed: setup -1.61 ns at
`nom_slow_1p08V_125C` (2 endpoints, both from the macro's `A_DOUT[10]`),
where the old flow gave +1.09 ns; typical +6.64 (was +8.24), fast +11.42
(was +12.43); 16,480 cells (was 15,109), 29.3% (was 27.2%). Details in
docs/AREA.md. The largest change is synthesis: LibreLane 3.1.0.dev4
defaults to `SYNTH_STRATEGY` `DELAY 4`, dev3 to `AREA 0` (FACTS T12), and
our `config.json` has never set it. The new flow also fails on a violation
at any corner (`TIMING_VIOLATION_CORNERS` `['*']`), which only makes the
flow say what D-037 already required.

**Options.**

1. Set `"SYNTH_STRATEGY": "AREA 0"` in `src/config.json` on
   `flow-ttihp27a`, with a comment naming this entry: the strategy every
   signed-off run of this design used. One hardening run; merge by D-037 if
   it meets all corners. Not proved to be enough: the PDK version, the CTS
   root buffer and the IO timing also changed, so the slow corner may come
   back below +1.09. `config.json` beyond `CLOCK_PERIOD` and
   `PL_TARGET_DENSITY_PCT` needs your word (CLAUDE.md), as D-041 and D-043
   had it.
2. `CLOCK_PERIOD` 20 -> 22 ns (allowed by CLAUDE.md with an entry).
   Rejected as a proposal: the USB device needs 48 MHz (20.83 ns) and the
   Ethernet transmitter 40 or 20 MHz; the datasheet's 50 MHz goes with it.
3. Try several strategies (`AREA 1` to `3`, `DELAY 0` to `3`), one run each,
   and keep the best. Two hours of the runner per try, for a margin option 1
   may already give.
4. Stay on `@ihp-cmos5l` (reverse D-046) and record that the shuttle's flow
   does not meet the slow corner with our settings. The organisers re-harden
   on their flow; a silent violation there is worse than one found now.

**Recommendation.** Option 1 now; if its slow corner is under +0.5 ns or
negative, option 3 with `AREA 1` and `AREA 2` before anything else. The
D-045 run (8x4) follows on whichever setting wins.

## D-048 (resolved) 2026-11-12 Ahan: yes, `SYNTH_STRATEGY` `AREA 0`

Ahan's answer to the OPEN entry: option 1. `"SYNTH_STRATEGY": "AREA 0"` is
set in `src/config.json` on `flow-ttihp27a`, with a comment naming this
entry, and the branch is hardened again; merge by D-037 (setup met at every
corner, under 40%, every precheck check passing, `gl_test` passing). If the
slow corner comes back under +0.5 ns or negative, the entry's fallback is
option 3 (`AREA 1`, `AREA 2`) before anything else; that is a new entry.
Rejected: options 2 to 4, for the reasons the OPEN entry gives.

## D-047 (resolved) 2026-11-12 Ahan: option 3, the rule in the contract and the RTL fixed as margin

Ahan's answer to the OPEN entry: both. SEMANTICS 0.5.1, 10.1: "SCK must be
low when CS_n falls and when it rises", so CS_n rises at least four cycles
after the last SCK rising edge; the datasheet (`docs/info.md`) says it, and
the reset-sequence miter assumes it (`tools/mutate.py`, VERIFICATION). In
the RTL, `imem_wdata` takes the high byte from `wdata_q`, the register the
other two-byte writes already use, so an IMEM_DATA pair whose last edge
comes one cycle before CS_n rises is written whole; this is outside the
contract now and no host may rely on it. The `rtl` subagent makes the
change on branch `d047` (master with `flow-ttihp27a` merged, so it is
measured on the new flow), with a directed cocotb test of the margin case;
hardening run, D-037 rule, and the `keyer_host.v` mutants on the changed
line judged again. The golden model has no SPI timing and does not change.
Rejected: option 1 alone (Ahan wants the margin in silicon), option 2
alone (the contract needs the sentence in any case).

## D-049 2026-11-12 OPEN: the slow corner on the `ttihp27a` flow, after D-048 did not help (not implemented; for Ahan)

**What happened.** D-048's run (43227914573, `AREA 0`) is worse than the
default (`DELAY 4`, 43211201559): -2.52 ns and 146 endpoints at the slow
corner against -1.61 and 2. The netlist is the old flow's size, the cell
libraries, LEF, extraction rules and SDC are identical (docs/AREA.md), so
the difference is in the new tools' placement and repair, and LibreLane
repairs only at the typical corner unless `PNR_CORNERS` says otherwise
(FACTS T13). Our +1.09 ns at the slow corner on the old flow was luck of
placement, never an optimisation target.

**Options.**

1. On `flow-ttihp27a`: `"PNR_CORNERS"` = the three STA corners in
   `src/config.json`, so placement and setup repair see the slow corner,
   and remove D-048's `SYNTH_STRATEGY` (back to the flow's default, which
   started from 2 violators instead of 146). One run; merge by D-037.
   Costs: repair buffers and some area (we are at 27%, the limit is 40%),
   a longer run.
2. The same with `AREA 0` kept: changes one thing instead of two, but
   starts repair from the worse netlist.
3. Leave `flow-ttihp27a` unmerged and stay on `@ihp-cmos5l` (D-046
   reversed): the old flow passes, and the post allows re-hardening for a
   newer flow after the deadline. But the template's flow would then fail
   on our design, and the organisers' own hardening is on that flow.

**Recommendation.** Option 1. It is the setting that makes the tool
optimise what the merge rule checks; the D-045 run (8x4) should carry it
too. If it does not close, option 3 for the submission, with the finding
written up for the organisers.

## D-049 (resolved) 2026-11-12 Ahan: yes, `PNR_CORNERS` on all three corners, `AREA 0` reverted

Ahan's answer: option 1. On `flow-ttihp27a`, `src/config.json` gets
`"PNR_CORNERS"` = `nom_fast_1p32V_m40C`, `nom_slow_1p08V_125C`,
`nom_typ_1p20V_25C`, and D-048's `"SYNTH_STRATEGY": "AREA 0"` is removed
(the flow's default `DELAY 4` again). One hardening run, recorded in
AREA.md with the two before it; merge by D-037. If that run still misses
the slow corner, no further iteration on the flow in this session: D-051 is
opened with the fallback of stating in the datasheet the slow-corner
frequency the run supports (period = 20 ns + the miss) next to 50 MHz at
the sign-off corner, and left for Ahan. Rejected: options 2 and 3.

## D-050 2026-11-12 Claude, at Ahan's request: which flow TTIHP27a requires (answer recorded; the choice stays open)

Ahan asked for Tiny Tapeout's own word on the flow version the TTIHP27a
shuttle requires at submission. What their sources say (fetched
2026-11-12, docs/FACTS.md T11, T14 to T16):

- The documented flow for IHP SG13CMOS5L is LibreLane 3.1.0.dev4, the
  default of `tt-gds-action@ttihp27a`: the local-hardening guide gives
  "export LIBRELANE_TAG = 3.1.0.dev4" and says the values may change. The
  template's `main` uses `@ttihp27a`.
- The submission app checks the PDK (FAQ: "This project was hardened for
  sky130A, but you are trying to submit it to a shuttle using
  ihp-sg13g2."). Both flows harden for `ihp-sg13cmos5l`.
- The submission records `FLOW_VERSION` and `PDK_VERSION` (`pdk.json`,
  written by the support tools); whether the app compares them is not
  public.
- No reachable source says a design hardened on the old flow
  (`@ihp-cmos5l`, LibreLane 3.1.0.dev3, PDK `2bbec755`) is refused, and
  none says it is accepted. The shuttle has no page yet
  (`tinytapeout.com/runs/ttihp27a/` is a 404).

**Answer.** The new flow is the documented one; that the old one is still
accepted is neither stated nor ruled out. Under Ahan's instruction this
is the "choose later" case, with the caveat that it rests on silence, not
on a statement. The question can be put to Tiny Tapeout (Discord) or to
the organisers (asic-competition@janestreet.com) in one line; sending it
is Ahan's call. Until then: if D-049 merges, master uses the new flow
anyway, and the old one is a fallback whose acceptance is unconfirmed.

## D-049 (addendum) 2026-11-12 Claude: the second timing sample of the new flow

As Ahan asked, the run of branch `d047` (43232242925: the `ttihp27a` flow
with `AREA 0`, plus the one-line D-047 RTL change) is recorded here: slow
corner -0.59 ns with 47 violating endpoints, against -2.52 ns and 146 for
43227914573 on the same flow and settings. Typical +7.15 (was +6.00), fast
+11.67 (+11.03). The two netlists differ in one multiplexer input, so the
1.9 ns between them is placement, not design: on this flow, without the
slow corner as a repair target, the slow-corner slack of this design is
noise of about +-1 ns around zero. That supports D-049's premise (repair
must target the slow corner) and says the old flow's +1.09 ns was a
margin of the same size as the noise. Branch `d047` is closed.

## D-051 2026-11-12 OPEN: the `ttihp27a` flow still misses the slow corner after D-049 (not implemented; for Ahan)

**What happened.** D-049's run (43241587919: `PNR_CORNERS` = all three
corners, `DELAY 4`) failed at -1.56 ns, 2 endpoints, at
`nom_slow_1p08V_125C`; typical +6.68, fast +11.44; 29.3%. Practically the
first run on this flow (-1.61). Per Ahan's instruction there is no further
flow iteration in this session. Why the setting did not help, from the
run's logs: post-CTS setup repair loads the slow corner and reports "No
setup violations found" (RSZ-0098); the paths become violating only once
routed, and the flow has no post-route setup repair step in its list.
That is a lead, not a tested fix: LibreLane's post-global-route resizer
(`RUN_POST_GRT_RESIZER_TIMING`) or a larger setup margin for the post-CTS
repair are the obvious next runs, each a `config.json` change for Ahan.

**The fallback Ahan named.** State in the datasheet the slow-corner
frequency the run supports, alongside 50 MHz at the sign-off corner:
period 20 ns + 1.56 ns = 21.56 ns, **46.4 MHz at `nom_slow_1p08V_125C`**
(1.08 V, 125 C), and 50 MHz at `nom_typ_1p20V_25C` (the CMOS5L sign-off
corner, FACTS T5). Consequence to state with it: the low-speed USB
device needs 48 MHz (20.83 ns), so at the slow corner it would be out of
specification; the Ethernet transmitter's 40 and 20 MHz and every other
program are inside it.

**State of master now.** Master is still hardened on the old flow, where
the D-047 merge run (43237692551) meets every corner (+1.93 ns slow). The
new flow lives only on `flow-ttihp27a`, unmerged. Whether TTIHP27a
accepts the old flow is not stated anywhere (D-050).

**Options for Ahan.**

1. The fallback above: keep master on the old flow for now, and if the
   submission must use the new flow, harden it there and put the two
   frequencies in the datasheet.
2. One or two more runs on `flow-ttihp27a` with the post-route repair (or a
   setup margin), in a later session.
3. Ask Tiny Tapeout (D-050) first, and choose between 1 and 2 on the answer.

Not decided here.

## D-052 2026-11-12 Claude, applying the D-037 rule: `d047a` is merged into master

Ahan asked for `d047a` to merge on its own result by the D-037 rule. Run
43237692551 on the branch (master + the D-047 RTL line, old flow): setup
+11.85 / +8.83 / +1.93 ns (fast / typical / slow), no violating endpoint,
hold clean, 27.2%, routing DRC, LVS and antenna 0, precheck 9 of 9,
`gl_test` passing; `check` (43242077988) green with 78 cocotb tests. The
rule is met; merged. Not in the rule and reported: one max-cap entry, the
macro's `A_DOUT[8]` at 66.4 fF against 64 fF at all corners (the D-043 kind
of entry, on a neighbouring pin; D-043's margin of 30 did not hold it this
time). The documented equivalents proved on the old RTL that the change
could touch (`host-37c45961`, `host-bf048322`) and the five proved today
are proved again on the merged RTL (15 to 16 s each). Rejected: nothing.

## D-051 and D-045 (resolved) 2026-11-12 Ahan: master moves to the `ttihp27a` flow at 8x4 before the freeze

Ahan's answer, to both open entries at once (neither of D-051's options
as written; no question to Tiny Tapeout needed):

- Master moves to the `ttihp27a` flow at 8x4 tiles before the freeze,
  whatever the slow corner gives. The post now says 8x4, so the 6x4
  result cannot be submitted anyway; the old flow (`@ihp-cmos5l`) is
  retired and is not a fallback.
- One bounded attempt at the slow corner first: a branch with the
  post-route setup repair enabled and a 1.0 ns setup margin on the
  resizer steps, run in parallel with an 8x4 baseline branch.
- If the attempt closes the slow corner, the two are combined and merged.
  If not, 8x4 is merged with the slow-corner criterion of D-037 waived,
  and the datasheet states the slow-corner frequency next to 50 MHz at
  the sign-off corner, with low-speed USB marked as a typical-corner
  program.

Ahan's full instructions follow in a separate message; the
implementation is recorded against them. Rejected: staying on the old
flow; asking Tiny Tapeout first; the datasheet fallback without an
attempt.

## D-045, D-051 and D-053 2026-12-11 Ahan (session 9): 8x4, a repair margin, and three hardening branches decide the flow

This replaces the plan of the previous entry (Ahan, session 9 instructions;
the schedule slipped a week and this session takes the freeze week's place).
The post was fetched again first (docs/FACTS.md section 7, 2026-12-11): it
still says "Set the tile size in info.yaml to 8x4" (C3), and now also
"Please stick to the Tiny Tapeout flow" with "the latest ttihp27a release"
for the custom GDS action (C12).

- **D-045 (decided): 8x4.** `info.yaml` `tiles: "8x4"` and nothing else of
  the design: same RTL, same macro placement `[12, 40]`, same PDN geometry.
- **D-053 (new): `DESIGN_REPAIR_MAX_CAP_PCT` 40** (was 30, D-043) on every
  branch below, for the one max-cap entry D-052 reported (`A_DOUT[8]`,
  66.4 against 64 fF): the margin of 30 cleared `A_DOUT[7]` and not its
  neighbour, so the margin is raised rather than waived.
- **D-051 (decided by hardening).** Three branches from the same master
  commit, all at 8x4 and with D-053, started at once:
  - (a) `t84-old`: the old flow (`tt-gds-action@ihp-cmos5l`), master's
    settings otherwise.
  - (b) `t84-new`: the `ttihp27a` flow (the workflow lines of D-046),
    `PNR_CORNERS` on all three corners (D-049), `SYNTH_STRATEGY AREA 0`
    not set (D-048 reverted).
  - (c) `t84-grt`: (b) plus the post-route setup repair and a 1.0 ns
    setup margin on the resizer steps. In LibreLane 3.1.0.dev4 (the
    `ttihp27a` default, FACTS T14) these are, from its own source (FACTS
    S26, T17): `RUN_POST_GRT_RESIZER_TIMING` 1 (enables step
    `OpenROAD.ResizerTimingPostGRT`; off by default, and the source calls
    it experimental with possible hangs and long run times),
    `PL_RESIZER_SETUP_SLACK_MARGIN` 1.0 (post-CTS, default 0.05) and
    `GRT_RESIZER_SETUP_SLACK_MARGIN` 1.0 (post-GRT, default 0.025).

**Merge rule, in order.** (c), else (b), if it meets setup at all three
corners with precheck all passing, `gl_test` passing and utilisation under
40%. Otherwise whichever of (b) and (c) has the smaller slow-corner miss,
if its precheck and `gl_test` pass, with D-054 written: the datasheet
states the slow-corner frequency that run supports next to 50 MHz at
`nom_typ_1p20V_25C` and marks `fw/usb_ls_device.s` as a typical-corner
program. Otherwise (a). Every run is recorded in AREA.md. After the merge
the other two branches and the stale ones (`flow-ttihp27a`, `d047a`,
`decode-onehot`, `serializer`, `sram-macro`) are deleted, locally and on
GitHub.

The `src/config.json` keys outside `CLOCK_PERIOD` and
`PL_TARGET_DENSITY_PCT` that this touches (`DESIGN_REPAIR_MAX_CAP_PCT`,
`PNR_CORNERS`, the three resizer keys) are covered by this entry, as
D-041, D-043 and D-049 covered theirs.

Rejected: (a) as the first choice (the post's C12 and the template both
point to `ttihp27a`); `GRT_RESIZER_ALLOW_SETUP_VIOS` or other resizer keys
(one bounded attempt, as Ahan set it); asking Tiny Tapeout first.

## D-051 (resolved by Ahan) 2026-12-11: the runs that decide it

Ahan resolved D-051 in session 9: the flow is decided by hardening, by the
merge rule of the entry above, which he set. The runs, all started
2026-12-11 from master 8f0492c plus one commit per branch (the RTL,
`src/*.v`, identical on all three and on master: `git diff` empty):

| Branch | Flow and settings | `gds` run |
|---|---|---|
| (a) `t84-old` | `@ihp-cmos5l`, 8x4, max-cap 40 | 48820628745 |
| (b) `t84-new` | `@ttihp27a`, 8x4, max-cap 40, `PNR_CORNERS` three corners | 48820628880 |
| (c) `t84-grt` | (b) + `RUN_POST_GRT_RESIZER_TIMING` 1, setup margins 1.0 ns post-CTS and post-GRT | 48820629172 |

Merge rule, in Ahan's order: (c), else (b), if it meets setup at all three
corners with precheck all passing, `gl_test` passing and utilisation under
40%. Otherwise whichever of (b) and (c) has the smaller slow-corner miss,
if its precheck and `gl_test` pass, with D-054 written. Otherwise (a).
Which branch merged, and why, is recorded below when the runs end.

## D-051 (resolved, corrected by Ahan) 2026-12-11: the old flow is out of the merge rule

This replaces the merge rule of the two entries above (append-only: they
stand as written, this one governs). Reason, from the post (FACTS C12,
C13): "Please stick to the Tiny Tapeout flow, since that's how the
winning designs get onto the shuttle"; "Use the latest ttihp27a release of
the action."; the sign-off asked for is "A clean run through the Tiny
Tapeout flow and precheck." So the old flow (`@ihp-cmos5l`) is no longer a
fallback.

- **(a) `t84-old`** (run 48820628745) is recorded in AREA.md as a
  reference only and is never merged.
- **Merge (c) `t84-grt`, else (b) `t84-new`,** if setup is met at all three
  corners, the `gds` job is green, precheck all passing, `gl_test`
  passing, utilisation under 40%.
- **Otherwise** merge whichever of (b) and (c) has a green `gds` job,
  precheck all passing and `gl_test` passing, with the smaller slow-corner
  miss, and write D-054 as planned (the datasheet states the slow-corner
  frequency that run supports next to 50 MHz at `nom_typ_1p20V_25C` and
  marks `fw/usb_ls_device.s` as a typical-corner program).
- **If neither new-flow run** has a green `gds` job with precheck and
  `gl_test` passing, merge nothing: write D-055 with the cause from the
  logs and the proposed fix on the `ttihp27a` flow, and stop for Ahan.

Before the merge, the releases and tags of `TinyTapeout/tt-gds-action` are
checked for anything newer than the `ttihp27a` ref the branches ran on; if
there is one, what changed and whether the merged run must be repeated on
it is recorded here. The final run (2026-12-31 to 2027-01-03) fetches the
post and the action's releases again that day and runs on the latest
`ttihp27a` release.

Rejected: (a) as a fallback (the post, C12).

**Addendum (same day): the `ttihp27a` ref the branches ran on.** Checked
before any merge, as the entry above asks (FACTS S27, T18):
`TinyTapeout/tt-gds-action` publishes no releases, only tags, and its
`ttihp27a` tag was moved on 2026-12-08 from `e7a50f8f46` to `715292c32f`,
which changes LibreLane from 3.1.0.dev4 to 3.1.0rc1 and the precheck's
CMOS5L PDK from `89d42ee6` to `e73adb40` (plus nested action versions).
The `t84-new` and `t84-grt` runs, started 2026-12-11, resolved
`@ttihp27a` to `715292c32f` (their logs say so), and nothing in the
repository is newer: **the merged run need not be repeated** on account of
the action. Two consequences: the November runs on this flow (dev4) are
not the same flow as these, so they are context, not a baseline; and the
resizer keys of `t84-grt` were checked again in the rc1 source (same
names, defaults and step order, FACTS T17).

## D-051 (resolved, second correction by Ahan) 2026-12-11: a fourth branch and the merge rule over three new-flow runs

Governs over the two session-9 entries above. Ahan, citing the post (FACTS
C12, C13): the old flow is not a fallback; `t84-old` (run 48820628745) is
recorded in AREA as a reference only and is never merged.

**Fourth branch `t84-margin`** (run 48846928408): `t84-grt` plus
`PL_RESIZER_SETUP_SLACK_MARGIN` 5.0, `GRT_RESIZER_SETUP_SLACK_MARGIN` 5.0
and `PL_TIMING_DRIVEN` true. Credit: AKLN0401/Nuntius, `src/config.json`
at commit 64aae83 (Apache-2.0; FACTS S28, T19), whose comments report the
placement and global-route estimates 2.4 (typ) to 4.6 ns (slow) optimistic
against sign-off, and that "3.0 left the slow corner at +0.35 ns locally
and failing in CI; 5.0 gives +1.10 ns."

**Merge rule.**

1. Merge the first of `t84-margin`, `t84-grt`, `t84-new` that meets setup
   at all three corners with the `gds` job green, precheck all passing,
   `gl_test` passing and utilisation under 40%.
2. Otherwise merge whichever of those three has a green `gds` job,
   precheck all passing and `gl_test` passing, with the smallest
   slow-corner miss, and write D-054 as planned.
3. If none has a green `gds` job with precheck and `gl_test` passing,
   merge nothing: write D-055 with the cause from the logs and the
   proposed fix, and stop for Ahan.

If `t84-margin` breaks hold or routing, the report says what broke. The
`tt-gds-action` check of the addendum above stands (the branches ran on
the newest `ttihp27a`, 715292c).

**Already known when this was written.** `t84-new` (48820628880) and
`t84-grt` (48820629172) both failed in `OpenROAD.GeneratePDN`, before
placement: `[PSM-0069] Check connectivity failed on VPWR`, after four
`[PSM-0043] Shorted shape on net VPWR to instance u_imem.u_sram` warnings
on Metal4 at x 28.19, 95.63, 163.07, 230.51 um, y 113.575 to 119.695 um.
`t84-margin` has the same PDN configuration, so unless rule 3's cause lies
elsewhere it will fail the same way.

## D-056 2026-12-11 Ahan: the freeze is split in two

- **RTL freeze**: tag `rtl-freeze` on the merged commit once `check` and
  the mutation campaign are done. From then on nothing under `src/*.v` or
  `info.yaml` changes.
- **Layout freeze, 2026-12-20**: `src/config.json` and `macro/` stay open
  until then for one purpose only: die art, if Ahan sends an image by
  2026-12-14. That is one run on a branch, by a session that first checks
  Tiny Tapeout's own guidance on art for this flow (FACTS rule), merged
  only by the D-051 rule with the slow corner still met. No image by
  2026-12-14 means no die art, and the layout freezes with the RTL.

Rejected: one freeze for everything (it would rule out die art);
leaving `config.json` open for timing work (the merge rule settles timing
now).

## D-055 2026-12-11 Ahan, implemented by Claude: the new flow's power grid, and the one PSM waiver

Ahan decided to fix the power grid on the `ttihp27a` flow instead of
stopping (`src/config.json`, `src/pdn_cfg.tcl` and the flow configuration
open for it until the merge; `src/*.v` and `info.yaml`'s pins closed).
Branch `t84-pdn`, from `t84-margin` (the Nuntius margins kept). Attempts,
one change each (WORKLOG):

1. 48848559233: our wrapper's fatal `check_power_grid` dropped and
   `ERROR_ON_PDN_VIOLATIONS` false (as Tiny Tapeout's SRAM example). Passed
   the power grid; stopped in `STAMidPNR` (STA-0103, BUGS 63).
2. 48849707575: `PNR_CORNERS` removed (rc1's resizer and CTS use
   `STA_CORNERS`, FACTS T22). Placed, routed, signed off (setup +13.55 /
   +10.01 / +3.98 ns); stopped in `OpenROAD.IRDropReport` on the same
   four shorts.
3. 48870999697: `RUN_IRDROP_REPORT` false. Cancelled by attempt 4's push.
4. 48881681070: the PSM check made fatal again in `pdn_cfg.tcl`, with the
   waiver below.

**The waiver (Ahan's condition 2).** `keyer_check_power_grid` runs
`check_power_grid` on every supply with an error file and stops the flow
unless (a) the check passes outright, or (b) the net is VPWR, the error is
PSM-0069, and the report lists exactly four violations, each of type
`Shorts`, sources `inst:u_imem.u_sram net:VPWR`, layer Metal4, at x
28.19-30.29, 95.63-97.73, 163.07-165.17, 230.51-232.61 um and y
113.575-119.695 um (the macro's OBS between VDD! and VDDARRAY!, local y
39.085-45.205). A fifth violation, a moved or missing box, another type,
net or layer, anything on VGND, or any other error is fatal.
`scripts/pdn_waiver_test/run.tcl` checks nine cases (the real report of
attempt 2 passes; eight others fail), 0 wrong.

**Why it is a stricter check, not a new short.** FACTS T23: PSM's
obstruction check (`ir_short.cpp`, `getMasterObstructions`) is new in the
OpenROAD that LibreLane 3.1.0rc1 pins and absent from dev4's. The same
four stripes passed the old PSM and LVS on `t84-old` (48820628745, 8x4,
LVS 0, precheck 9/9) and on the November dev4 run 43241587919 (6x4,
LVS 0). The macro's GDS has no Metal4 at the crossings (0 polygons; 16 in
the VDD! column below as the control). Both sides of the OBS are pins
tied to VPWR (PDN_MACRO_CONNECTIONS).

**Precedent.** LibreLane's own `scripts/openroad/pdn.tcl` runs the same
check inside a `catch` and leaves the verdict to `ERROR_ON_PDN_VIOLATIONS`,
whose description says the violations may be ignored "if LVS passes"
(FACTS T20); Tiny Tapeout's SRAM example and Nuntius set it off entirely
(T21). Ours is narrower than either. The rule it follows is BUGS 55's: a
waiver is written for one cause and must not cover another.

**What is still not checked.** `RUN_IRDROP_REPORT` stays false: rc1's
`analyze_power_grid` stops on the same four shorts and has no waiver
hook, so the IR-drop report the post's FAQ suggests reading cannot run on
this flow with this macro. Connectivity of the real metal rests on LVS and
the precheck; the old flow's IR report on the same stripes (t84-old)
gave a worst drop of 0.23 mV.

**Merge.** By D-051 (second correction), with Ahan's three conditions:
the full run clean (routing DRC 0, Magic and KLayout DRC as before, LVS 0,
precheck all passing), the waiver as above, and the slow corner among the
corners repaired (resizer and CTS logs). Outcome below.

Rejected: `RUN_IRDROP_REPORT` and `ERROR_ON_PDN_VIOLATIONS` off with no
check of our own (hides any other power fault); editing the macro LEF to
remove the OBS (the post's FAQ: "Please don't edit only the LEF");
pinning LibreLane 3.1.0.dev4 under the action (not the latest
`ttihp27a`, FACTS C12).

## D-051 and D-055 (outcome) 2026-12-11 Claude, applying Ahan's rule: `t84-pdn` is merged

Run 48881681070 (`t84-pdn` 81fb6ab, D-055 attempt 4) meets every term of
the merge rule: setup at all three corners (+13.55 / +10.01 / +3.98 ns),
`gds` green, precheck all passing (10/10), `gl_test` passing, utilisation
21.3% (< 40%). Ahan's three conditions:

1. No real short hidden: routing DRC 0, Magic DRC the same 29,294 markers
   as `t84-old` (all inside the macro), KLayout SG13CMOS5L DRC clean in
   the precheck, LVS 0. The new error is a stricter check (FACTS T23).
2. The waiver covers only the four known shorts (D-055, tested by
   `scripts/pdn_waiver_test/run.tcl`); the run logged exactly those four
   and VGND passed.
3. The slow corner was repaired: the resizer and CTS steps defined and
   loaded all three corners (AREA, run 48881681070).

Merged into master as 582263d. D-054 (the fallback) was not needed. The
other branches (`t84-old`, `t84-new`, `t84-grt`, `t84-margin`,
`t84-pdn`, `flow-ttihp27a`, `d047a`, `decode-onehot`, `serializer`,
`sram-macro`) are deleted. `rtl-freeze` follows once `check` is green on
the merged commit (D-056).

## D-057 2026-12-11 Ahan: hardware bring-up for the demo (reverses D-035 for the demo)

Ahan bought a Sipeed Tang Primer 25K with its Dock, a Digilent Analog
Discovery 3, an SSD1306 OLED, an 8-LED WS2812 stick and a passive buzzer,
and asked for the chip's RTL to be run on the FPGA for the demo
(session 10 task). D-035 ("no hardware bring-up") no longer holds for the
demo; it still holds for the chip itself, which is frozen (D-056): the
board work changes nothing in `src/*.v`, `info.yaml`, `src/config.json`
or `macro/`, and a bug it exposes in the RTL stops the work and goes to
Ahan.

How (Claude, within the instruction): `fpga/tangprimer25k/` in the shape
of `fpga/alhambra2/`; the chip's sources unchanged with
`KEYER_IMEM_FLOPS`; program memory and FIFOs in block RAM; the core on
the 50 MHz crystal (the ASIC's sign-off clock, so firmware constants are
the ASIC's); the host SPI driven by a UART-to-SPI bridge in the board
wrapper, which `tools/keyerhost.py --serial PORT` speaks; the bitstream
and the post-synthesis simulation built with the same `synth_gowin`
options (`-nolutram -noalu`, BUGS 74), so what is simulated is what is
loaded. Rejected: driving the SPI pins from the AD3's digital outputs
(the AD3 is needed for captures, and its pattern generator cannot answer
MISO); the Alhambra II (not bought; 12 MHz clock); a soft CPU on the
FPGA as the host (more to verify than the bridge).

## D-058 2026-12-14 Ahan: the full-song demo, with the buzzer on the top line

Ahan gave a song of his as a MIDI file (a Basic Pitch transcription;
1,370 notes over 3 min 37 s, one channel, polyphonic). The plan, in his
words: the chip sends the whole song as MIDI at 31,250 baud, every message
at its planned time, streamed from the host through the bridge; the AD3
records the MIDI pin for the whole length; a script turns the capture
back into a .mid and compares every message and its timing with his file;
he plays the result in GarageBand. The buzzer plays one part live and
the LEDs follow it. All new firmware and tools; nothing under `src/`
changes (D-056).

Buzzer part: **A, the top line**: the highest note of each onset group
(onsets within 30 ms), between MIDI 58 and 86, cut at the next chosen
onset. Chosen by Ahan from three 20-second renders of the buzzer pin's
exact edges (2026-12-14). Rejected: B, the bass line (low notes, raised
by octaves to MIDI 36 and up, likely weak on a small buzzer); C, a click
on each beat (the beat had to be estimated from the onsets, 81 bpm).

His song files stay out of git until he approves them (`captures/song/`,
ignored). Tests use made-up sequences only.

How (Claude, within the instruction): thread 0 sends MIDI only, on one
grid that is never restarted, with running status (a status byte that
repeats is left out on the wire, which carries the same messages). Thread 1
plays the buzzer and draws the LED frames, which follow the same notes.
The host feeds whichever inbox is due first. Messages that share a file
tick go out back to back: at 31,250 baud a 2-byte message takes 0.64 ms,
so in a group of four the last is 1.92 ms late at best. That limit is
the wire's, and the comparison reports it per message. Rejected: LED frames on
thread 0, as in fw/melody.s (each frame holds MIDI off for about 0.25 ms
and adds 8-byte events to the inbox that has the bursts); sending Note-Off
as Note-On with velocity 0 for running status throughout (it changes the
messages in his file).

How the feed works (Claude, settled while testing, before any of this was
committed):
- Thread 0's event header is one byte (`n:2 long:1 w:5`) when the wait
  is 31 ticks or less, two otherwise; a wait over 8,191 ticks gets
  filler events. Thread 1's LED frame is 4 bytes (`2 mask gr b`, each
  colour at most 15), so a note's frame, rest and tone fit in one inbox.
- Each host loop is one bridge batch of at most 48 request bytes: the
  writes for both inboxes, any outbox reads, then a levels read.
  `keyerhost.BRIDGE_WINDOW` goes from 32 to 48 for this (bench, this
  date: 2,000 batches of 48 bytes all came back right, each in one
  round trip, median 6.0 ms, p99 6.45 ms, the longest 11.0 ms).
- The plan is made safe by a worst-case bound (`song.feed_bound`), not
  by simulating the loop: an event can always be written by two loops
  after the room for it opens, at loops of up to 8 ms in any phase. A
  message the bound says could be late is planned later (held back),
  so it still goes out whole and on its own planned cycle. His song:
  6 messages held, 5.2 to 7.2 ms after the file; every other message
  within 16 us of the file's time (the 32 us grid) or behind the one
  before it on the wire. A loop longer than 8 ms (one in 2,000 on the
  bench) can still make a message late; the thread then flags it
  (0xE0) and sends it whole one tick after it arrives, and the check
  reports its time.
- Rejected: simulating the loop at a set of round trips and phases and
  holding until none is late (tried: between the tried values 115
  events were late, BUGS 84); 12 ms loops (13 messages held, up to
  15 ms late, for a loop length seen once in 2,000).

## D-059 2026-12-15 Ahan: a new song file, trimmed to what plays

Ahan replaced the song with a MIDI file he bought (20 tracks, all 16
channels, 8,332 messages over 289 s). It does not fit the host feed: one
tick holds 111 messages (instrument, volume, pan and effect setup for
every channel, plus the opening chord), and a passage repeats notes of no
length (On and Off of one key in one tick, several times). Planned as it
was, 1,760 messages had to be held back, up to 0.7 s late.

He was offered a faster host feed (the host sends from the plan's pop
times instead of waiting for a levels read; a probe on the board found a
write lands 5.71 to 7.09 ms after it is sent, against the chip's clock,
so it looked possible). He chose instead (verbatim): "you can cut all the
udeless stuff from the midi file to reduce the size by a lot as long as
it still plays fully in garage band. also, remember the main project is
a protocol emulator asic, this is just a demonstration". He listened to
the trimmed file in GarageBand: "Yes, sounds complete".

`song.py trim` leaves out:
- notes of no length;
- controllers 2 (breath), 91 and 93 (reverb and chorus amounts) and 121
  (reset all controllers);
- the drum channel's Note-Offs (channel 10, which GarageBand shows as a
  drum kit).

That keeps 5,708 messages. Every Note-On, every other Note-Off,
instruments, volume and pan stay.

The planner also changes, for every file:
- The setup messages at the first tick go out in the lead-in, 4 ms
  apart, before the first notes.
- The buzzer's top line leaves out the drum channel.
- A late filler holds the message before it (a filler cannot be held
  itself).

The trimmed song: 598 messages held back, median 17 ms. The opening
chord (about 57 notes at once) runs up to 66 ms late; the wire alone
needs about 40 ms for it.

Rejected:
- The faster feed: hours of new host code for a demo.
- Sending the file untrimmed with the current feed: 0.7 s late in
  places.

## D-060 2026-12-15 Ahan: the song files stay out of git

The repo is public, and `new_final.mid` is a file Ahan bought; the
trimmed copy, the plan and the chip's MIDI and WAV are the same music.
The demo is a recording, and the repo already holds what it rests on:
`fw/song.s`, `tools/song.py`, BENCH 4.6's procedure and results, and
tests on made-up notes. Asked whether keeping them out hurts the demo,
then (verbatim): "Keep them out". `captures/` stays ignored.

The same licence question applies to a published video of the demo;
Ahan checks the licence before posting one (not checked here).

Rejected: committing every song file (a bought file in a public
history, which is not rewritten); committing them and never pushing (a
trap for the next push).

## D-061 2026-12-15 Ahan, implemented by Claude (session 11): the official power grid, ExtendPowerStripes

Ahan's instruction (session 11, step 1): compare our power grid with Tiny
Tapeout's `ttihp-cmos5l-sram-example` and Ken Pettit's two-macro
walkthrough, adopt the official approach so the macro is powered the way
the post's FAQ describes and the IR-drop report can run and show every
VPWR/VGND shape connected; keep the narrowed waiver only if the official
approach still trips OpenROAD's obstruction check, and explain why. It
must scale to several macros. Work on branch `multi`; master and
`rtl-freeze` stay the fallback.

**The FAQ (FACTS C20, fetched 2026-12-15).** A custom `pdn_cfg.tcl` is
fine "but it still needs" the example's `ExtendPowerStripes` step; then
LVS must match and the IR-drop report must say every VPWR/VGND shape is
connected. Master has neither: its `pdn_cfg.tcl` (D-025, after
tt_um_loom) runs pdngen with the macro released so the tile stripes run
through the macro's columns, and D-055 turned the IR-drop report off.

**The comparison.**

| | master (D-025, D-055) | the example (S29, 15ac9bc856) | Ken Pettit's prism (walkthrough of 2026-09-29; repository at d523231afb) |
|---|---|---|---|
| `pdn_cfg.tcl` | LibreLane default plus a pdngen wrapper, a stripe verifier and the PSM waiver | LibreLane default without the macro grid | the same recipe (the example credits it) |
| Macro power | the tile grid (pitch 67.44, offset 26.36) aligned to 4 of the macro's columns | `Project.ExtendPowerStripes` after `OpenROAD.GeneratePDN`: tile stripes over the SRAM removed, full-height stripes drawn on the macro's own columns, pairs completed per region, optional every-other pairs over the arrays | the same step, every-other pairs, two macros |
| Grid | 67.44 / 2.1 / 3.52 / 26.36 | 44.96 / 2.1 / 3.52 / 6.15, macro at x 3.36 | the same as the example |
| `ERROR_ON_PDN_VIOLATIONS` | false, with our own fatal check and a 4-box waiver | false ("errors are expected at this stage") | false |
| IR-drop report | off (D-055) | on (default) | on; its `local_build/metrics.json` reports worst drop 0.75 mV and **783,798 power-grid violations** (394,286 VPWR, 389,512 VGND) with 1,001 PSM-0038 warnings, so that build is not an example of "every shape connected" |
| Several macros | the verifier handles any number; one placed | the step handles any number (README "multi-instance") | two, at x 3.36, y 3.78 (FS) and 340.2 (N), the same x rhythm of 44.96 |

**What is adopted (this commit).** `src/pdn_cfg.tcl` is the example's
file unchanged below a header; `librelane_plugin_sram_pdn.py` and
`odb_stripes.py` are copied unchanged to the repository root (LibreLane
loads `librelane_plugin_*` from the directory it runs in); `src/config.json`
gets the example's `meta` block, `EXTEND_STRIPES_SRAM_ARRAY_EVERY_OTHER`
true, its grid numbers and the macro at [3.36, 3.78] FS; `RUN_IRDROP_REPORT`
is no longer set to false. The keys that change (`meta`, `MACROS`
location, `FP_PDN_VPITCH`, `FP_PDN_VOFFSET`, `EXTEND_STRIPES_*`,
`RUN_IRDROP_REPORT`) are covered by this entry. The `gds` trigger gains the
two root files (trigger block only, D-022). Several macros: one per core
at x = 3.36 + 44.96 k (D-062 places them).

**The expected obstacle, before the run.** OpenROAD's PSM in LibreLane
3.1.0rc1 (`librelane/OpenROAD` v26.4.post5, FACTS S32, T23) checks every
fixed instance's obstructions against the power net (`findShorts` ->
`getMasterObstructions`, `ir_solver.cpp`, read again 2026-12-15): the
macro's LEF has a Metal4 OBS across each VDD!/VDDARRAY! column between
local y 39.085 and 45.205, and `getMasterObstructions` removes only the
pins from it. Any stripe that serves a bit-cell array (VDDARRAY!) runs
across that bar, so ExtendPowerStripes cannot avoid it either, and
`analyze_power_grid` has no option to skip the check (`pdnsim.tcl`:
`-enable_em -allow_reuse` only). If the run stops in
`OpenROAD.IRDropReport` with PSM-0069 on those crossings, the waiver
comes back as step 1 allows, rewritten for ExtendPowerStripes and for any
number of macros. Outcome below.

Rejected: keeping the D-025 wrapper (the FAQ says the step is still
needed); editing the macro LEF (the FAQ: "Please don't edit only the
LEF"); setting `EXTEND_STRIPES_SRAM_ALL_COLUMNS` (not an option of the
example's plugin; every-other is the example's and Ken Pettit's choice).

## D-062 2026-12-15 Ahan, specified by Claude (session 11): Keyer-N, N copies of the frozen core, N = 2

**Ahan's instruction (step 2).** N copies of the frozen core, each with
its two threads, 256-word SRAM, FIFOs, timers, serializer and capture;
the core's modules unchanged byte for byte (a check script compares them
with `rtl-freeze`); a pin crossbar (every input to every core; a
host-written ownership table; a push-pull pin has at most one owner; an
open-drain pin may have several and is the wired-AND of them; unowned
pins released; every core reads the pad level); a host core select, the
IRQ as the OR of the cores' with a register saying which, a synchronised
start; the same 24-pin numbering in every core, firmware pins set at load
time (`-D`). The existing core sections of SEMANTICS do not change. N
from data: the largest N with utilisation at or under about 55% and a
hardening run under about 4.5 hours. Reason (FACTS C3, C17): the winner
takes a full 8x4 slot and the post favours designs that use it (one core
uses 21.3%); concurrency and both roles are "a plus".

**Specification:** SEMANTICS 0.6, section 16 (new). In short:

- **Tile** = the frozen single-core design (`tt_um_ahan17x_keyer` at
  `rtl-freeze`), instantiated N times as module `keyer_tile`, whose file
  is the frozen top with only the module name changed. All seven frozen
  modules (`keyer_core`, `keyer_pins`, `keyer_fifo`, `keyer_imem`,
  `keyer_capture`, `keyer_ser`, and also `keyer_host`) are byte-identical
  to the tag; `scripts/check_frozen.sh` checks it (D-062 adds the host to
  Ahan's list: keeping each tile's host interface unchanged means the host
  protocol of section 10 stays proven per tile).
- **Host front end** (`keyer_front`, new): registers 0x70 CORESEL, 0x71
  IRQSRC, 0x72 OWN, 0x73 MCID, chosen from the numbers every tile ignores,
  so a selected tile sees a front-end transaction as a no-op. A tile's
  CS_n is gated by `sel`, which changes only between transactions.
  Several tiles selected = one write to all of them in the same cycle
  (the synchronised start). MISO is the OR of the tiles' and the front
  end's; IRQ is the OR of the tiles'.
- **Crossbar** (`keyer_xbar`, new, combinational): per output pin an
  N-bit owner mask; one owner passes through; several owners make the pin
  wired-AND (open-drain: low if any owner drives 0), so a push-pull drive
  can only ever reach a pad with one owner; no owner releases the pin.
- **Reset** selects tile 0 and gives it every pin: the design is then the
  frozen one, cycle for cycle (16.4), which step 3 proves.

**Choice of N (data).** Yosys 0.69 (Homebrew) against the CMOS5L typical
liberty (IHP-Open-PDK `dev` 5f23aff), the frozen design repeated N times
with the outputs XORed so nothing is removed, the macro black-boxed
(standard cells only, before placement):

| N | Synthesised cells (um^2) | Projected placed area | Projected utilisation of the 8x4 core (1,208,170 um^2) |
|---|---|---|---|
| 1 | 158,252 | 229,213 + 28,127 macro | 21.3% (measured, run 48881681070) |
| 2 | 313,147 | 453,400 + 56,254 | **42%** |
| 3 | 468,057 | 677,700 + 84,381 | 63% |
| 4 | 622,533 | 901,300 + 112,508 | 84% |

The projection scales the synthesised area by the measured N = 1 ratio
(229,213 um^2 of placed standard cells, CTS and repair buffers included,
for 158,252 synthesised: 1.448). The front end and crossbar add well under
1% (a few hundred cells). N = 3 is 8 points over the bound and N = 4 does
not fit, so **N = 2**. Hardening time: N = 1 took 1 h 03 to 1 h 19 on
`ttihp27a`; N = 2 has twice the cells at 42%, which by the same flow
should take about 2 to 3 hours, inside 4.5 (to be measured on the first
run, AREA). The RTL keeps `NCORES` a parameter (1 to 8), so the choice is
one line.

Consequence for step 7: the bench scenario "two cores arbitrating CAN,
the song on another core, the OLED or LEDs on the next" needs at least
three cores; with N = 2 it becomes four threads on two cores (D-063 and
step 7 say how). Recorded for Ahan; not a reason to break the 55% bound.

**Macros.** One per tile, instance `tile[k].u_tile.u_imem.u_sram`, FS, on
the D-061 grid: tile 0 at [3.36, 3.78], tile 1 at [3.36 + 32 x 44.96,
3.78] = [1442.08, 3.78], so the two cores sit at the two ends of the die.

Rejected: one shared host module with N register banks (rewrites the
proven host interface); per-pin push-pull with several owners resolved by
priority (a push-pull high could fight a low: not a real bus); letting a
core read the pad of a `uo` pin (needs a change to `keyer_pins`, which is
frozen); N = 3 (63%).

## D-064 2026-12-15 Claude (session 11), within Ahan's step 5: the CAN 2.0A node, 250 kbit/s

`fw/can.s` is one node per core: thread 0 is the bit engine (sample,
destuff, CRC-15, ACK, arbitration with the undo of a lost bit, error flag,
the record of every frame), thread 1 holds the frame to send as 96 bits
in r0..r5 and offers it one bit at a time on core-private `uo` pins, so a
lost or unacknowledged frame is sent again with no help from the host.

**Bit rate: 250 kbit/s**, the fastest standard rate (FACTS O25) that fits.
The longest path from a bit start to its sample point is 73 slots (the
transmit loop: `keyerasm --check-timing`), and the sample point at 87.5%
(FACTS O28) leaves 88 slots at 50 MHz and 105 at 60. 500 kbit/s leaves 44
and 53: `test_sample_point_margin` shows the firmware late there.
CLK_HZ and CAN_BPS are `-D` symbols (D-063 to come).

**Program memory forced three choices** (256 words, both threads; it
fills 256):
- the host packs the frame's bits (SOF to the last data bit, 12 bytes,
  `tools/can_host.py pack_frame`); stuffing, CRC, ACK, arbitration and
  retransmission stay in the firmware. Building the layout from ID, DLC
  and data in thread 1 cost about 20 words more.
- every node records every frame on the bus, its own included (a CAN
  controller's self-reception). Leaving its own frames out cost 10 words,
  and the one-bit-late push that makes the record of a lost arbitration
  right works the same either way.
- the status after a record is the receiver's CRC register (0 = good),
  with bit 0 set for an error, instead of a computed byte.

Not implemented, documented in the header: remote frames as such,
overload frames, error frames for CRC errors (the receiver withholds the
ACK), resynchronisation inside a frame (hard sync on SOF only, FACTS
O27), fault confinement. A node with a frame waiting that sees another's
SOF joins the arbitration (FACTS O26's rule for the third intermission
bit, applied while idle).

Rejected: the host re-sending a lost frame (frees about 20 words but the
retry would wait for the host); 500 kbit/s (above); one thread per node
(eight registers cannot hold a frame and run the engine).

## D-063 2026-12-15 Ahan (step 4 of session 11), recorded by Claude: 60 MHz first, every firmware's timing from CLK_HZ

Ahan's step 4: harden at 60 MHz (`CLOCK_PERIOD` 16.667 ns), the demo
board's clock (FACTS C15: integer dividers from 120 MHz), and if the slow
corner fails, at 50 MHz (20 ns, today's value). Every firmware's timing
constants derive from a `CLK_HZ` symbol set at load time (`-D`, the
assembler's predefines), and every firmware and lockstep test runs at
both 50 and 60 MHz. How to test says how the board's clock is set for
the clock chosen, and that 10BASE-T needs an oscillator (FACTS C15).

This entry covers the `CLOCK_PERIOD` change in `src/config.json`
(CLAUDE.md). `fw/can.s` already works this way (D-064); the other
firmware follows.

Rejected: 50 MHz first (the board's integer dividers give 60, and 50 needs
a fractional PWM; 60 is what Tiny Tapeout confirmed, FACTS C15); a
clock between the two (no firmware or board reason).

## D-065 2026-12-15 Claude (session 11): D-061's outcome, the narrowed waiver stays

Run 49634432923 (D-061's commit 6a01ee6, the official recipe) placed and
routed with no DRC and stopped in `OpenROAD.IRDropReport` with PSM-0069.
Every short it lists is a VPWR Metal4 stripe over the macro's Metal4 OBS at
the VDD!/VDDARRAY! split, nine of them, as D-061 predicted (FACTS T24).
The macro's GDS has no Metal4 there (FACTS T23), so LVS and the KLayout
DRC of the precheck, which read the GDS, are the checks of the real
metal.

So, as step 1 allows: the official grid stays (pdn_cfg.tcl,
ExtendPowerStripes, the macro at the example's place), and
`RUN_IRDROP_REPORT` goes back to false, the waiver of D-055 narrowed to
this one cause. Why it must stay: rc1's OpenROAD treats a fixed
instance's LEF obstructions, minus its pins, as metal no supply shape may
touch (`getMasterObstructions`, FACTS T23); the bar across each
VDD!/VDDARRAY! column is in the LEF, every stripe that powers a bit-cell
array crosses it, and `analyze_power_grid` has no option to skip the check.
It scales to any number of macros (nothing in it names an instance).

What it costs: no IR-drop numbers and no PSM connectivity report in the
run. Open (HANDOFF): a LibreLane step after ExtendPowerStripes that runs
`check_power_grid` and passes only if every short is a supply stripe
inside some macro instance's OBS band (computed from each instance's
placement and orientation) and nothing is unconnected, as D-055's check
did for one fixed macro, so the waiver covers this cause and no other.
It was not written blind: only a full run can test it.

Rejected: editing the macro LEF to drop the bar (the FAQ: "Please don't
edit only the LEF"); stripes that avoid the bar (they would not power the
array); an older OpenROAD (the tag pins it).

## D-066 2026-12-15 Ahan, recorded by Claude: one default clock, the hardened one

Once `gds` 49663652464 reports, the board driver's default clock
(`keyerhost` `clock_hz`: BoardTransport, BridgeTransport, SerialTransport)
and every firmware's default `CLK_HZ` become the clock the chip is
hardened at: 60 MHz if the slow corner meets setup, 50 MHz otherwise
(D-063). Nothing may silently assume the other clock. A tool or test that
runs at a different clock says so explicitly (the 50/60 MHz test pairs of
D-063 pass `clk_hz`). Until gds reports, the defaults stay at 50 MHz.

Rejected: keeping 50 MHz as the default while hardening at 60 (a host
tool and the chip would disagree); defaults that differ per file (today's
state before step 4, BUGS 95).

## D-067 2026-12-15 Claude (session 11), Ahan asked for the check: `pdn_check`, the power-grid evidence; a plan for the flow

**Ahan's instruction.** Build the check of D-065's open item now, without
touching `src/`, `info.yaml` or `macro/`; it is a check, not the fix.
Answer whether the design needs Tiny Tapeout's `ExtendPowerStripes`, per
the FAQ and the CMOS5L SRAM example; if it does, plan the config change for
the next hardening run, so the final design follows the official recipe and
the IR-drop report shows every VPWR/VGND shape connected.

**Answer.** Yes, it needs the step (FACTS C20: "A custom pdn_cfg.tcl is
fine, but it still needs that step"), and it has had it since D-061
(6a01ee6): `src/config.json` inserts `Project.ExtendPowerStripes` after
`OpenROAD.GeneratePDN` with the example's plugin and numbers, and gds
49663652464 (N = 2) ran it on both macros. The final design already
follows the official recipe. What it cannot do on this toolchain is pass
the stock IR-drop report: the example itself, checked by rc1's PSM, fails
with the same nine shorts in the same nine OBS band rectangles (FACTS T25);
it passed on 3.1.0.dev4 only because that OpenROAD did not look at
obstructions (FACTS T23). The macro's GDS has no Metal4 in any of the 57
Metal4 OBS rectangles (`tools/test_pdn_check.py`), so the shorts are in the
abstract only (FACTS T26).

**The check (built, `.github/workflows/pdn_check.yaml`,
`scripts/pdn_check.{py,tcl}`, `scripts/pdn_check_step.py`).** On a finished
gds run's `GDS_logs`, in the same image (`librelane:3.1.0rc1`), nothing in
the run changed:
1. Pass 1: `check_power_grid` on VPWR and VGND of the final ODB. Passes
   only if nothing is unconnected and every short is a supply net on
   Metal4 against an SRAM instance, wholly inside one Metal4 OBS
   rectangle of that instance (placement and orientation applied, so any
   number of macros) that has no Metal4 in the macro's GDS.
2. Pass 2: those rectangles, and only those, are removed from a copy of
   the macro LEF; every SRAM instance is swapped to it in a scratch ODB;
   LibreLane's own `OpenROAD.IRDropReport` step (its config generated from
   the run's STA step: equal, key for key, to the step's own config in run
   49634432923) must print "All shapes on net VPWR are connected" and the
   same for VGND, with no error. It gives the worst IR drop.
3. Its own test: one VPWR rail cut off (132 vias deleted) must fail pass 2.

Results (run 49684200615): N = 2 run 49663652464: 18 shorts, 9 per
macro, nothing unconnected; both nets connected; worst IR drop 0.230 mV
(VPWR), 0.236 mV (VGND); the cut rail refused (2,005 problems). N = 1 run
49634432923: 9 shorts; connected; 0.219 / 0.140 mV. Gate for the merge:
`pdn_check` green on the exact gds run being merged (add it to
`scripts/pdn_check_runs.json`).

**Plan for the next hardening run (proposed; needs Ahan's go-ahead,
because it changes `src/config.json` and starts a gds run).** Put the same
check inside the flow, so the run itself carries the IR-drop report:
- A plugin step `Project.SramIRDropReport` (a new
  `librelane_plugin_sram_irdrop.py` at the repository root, beside the
  example's plugin), a subclass of `OpenROAD.IRDropReport`: it runs pass
  1 on the step's input ODB, builds the swapped scratch ODB, runs the
  parent step's IR-drop script on it, writes `irdrop.rpt`, and raises a
  step error on any problem of pass 1 or 2. The state it passes on is its
  input state, unchanged: no delivered view (ODB, DEF, LEF, GDS, netlist)
  sees the stripped LEF.
- `src/config.json`: `"+OpenROAD.STAPostPNR": "Project.SramIRDropReport"`
  in `meta.substituting_steps` beside the ExtendPowerStripes entry;
  `RUN_IRDROP_REPORT` stays false (the stock step would stop the flow on
  the abstract shorts).
- Before the gds run, `pdn_check.yaml` runs the plugin step standalone
  (`python3 -m librelane.steps run --id Project.SramIRDropReport`) on run
  49663652464's artifacts, so the hours-long run is not the first test.
- The same run could also carry a fix for the seven slew violations on
  tile 1's SRAM address pins and the cap violation on tile 0's `A_DOUT[3]`
  (AREA, run 49663652464), a separate decision.

Rejected: editing the macro LEF in the repository (the FAQ: "Please don't
edit only the LEF", and the delivered abstract would differ from the PDK's);
moving the stripes off the band (they would not power the array, D-065);
keeping only the CI check with no step in the flow (it is evidence, but
the run's own report would still say nothing, which is what the FAQ
asks for).

## D-067, Ahan's decision (2026-12-15, recorded by Claude): no in-flow IR-drop step

Of D-067's plan, the in-flow plugin step is **not** built. `pdn_check`
(self-testing, run against every hardening run, `scripts/pdn_check_runs.json`)
is the power-grid connectivity evidence; a merge needs it green on the exact
run. VERIFICATION layer 7 and FACTS T25 record that Tiny Tapeout's own SRAM
example fails the same stock check on LibreLane 3.1.0rc1, with the evidence.
An issue for Tiny Tapeout is drafted in `docs/upstream/tt-sram-psm-issue.md`;
Ahan posts it.

## D-068 2026-12-15 Ahan, recorded by Claude: the SRAM pins' slew and cap, fixed at the cause

Run 49663652464 (N = 2) has max slew 7 (tile 1's SRAM `A_ADDR`, slow
corner, worst 0.823 ns against 0.595) and max cap 1 (tile 0's `A_DOUT[3]`).
Fix the cause first: each core's SRAM next to its own core's logic (macro
placement and, if needed, placement regions), so the address pins are not
driven across the die; buffering or the repair margins only if placement is
not enough. **Merge rule** (adds to step 6): 0 max slew and 0 max cap, setup
met at all three corners at 60 MHz, gds green, precheck, gl_test, LVS 0,
pdn_check green. Rejected: raising `DESIGN_REPAIR_MAX_SLEW_PCT` /
`_CAP_PCT` first (treats the symptom; long wires stay).

## D-069 2026-12-15 Ahan, recorded by Claude: three cores, a parallel experiment

On a side branch, one N = 3 hardening run with the D-068 fix, plus the
N = 3 lockstep and crossbar proofs. Adopt N = 3 only if it passes all of
D-068's rule, utilisation stays at or under about 65% (D-062's bound of 55%
is relaxed for this experiment only), the run finishes in under 4.5 hours,
and its verification passes, all by **2026-12-22**. Otherwise stay at
N = 2. The main line (two cores, CAN, bench prep) does not wait for it.
The 2026-12-26 time box is unchanged.

D-069, the branch (2026-12-15): `n3` from `multi` at the D-068 commit. `src/config.json`: a third SRAM
`tile2.u_tile.u_imem.u_sram` at [542.88, 3.78] FS (3.36 + 12 x 44.96, beside tile 1), its two
`PDN_MACRO_CONNECTIONS` lines, `SYNTH_PARAMETERS` ["NCORES=3"] (Yosys `chparam` on the top; the RTL
default stays 2 unless N = 3 is adopted, then the rtl subagent changes it), and **`PL_TARGET_DENSITY_PCT`
60 to 74** (CLAUDE.md asks a DECISIONS entry: N = 3 projects to 64% utilisation, over a target of 60,
which would stop global placement with GPL-0302; 74 leaves 10 points). On this branch only.
## D-070 2026-12-16 Claude, Ahan delegated it: Q23 settled, MISO in the cycle that acts on CS_n high

SEMANTICS 10.1 said MISO is 0 "while CS_n is high as seen through the
synchroniser" and that a read carries data "until the interface acts on
CS_n high". The two disagree in the acting cycle a (pad rise + 2), when the
synchroniser already shows CS_n high. The frozen tile (`keyer_host`,
byte-identical to `rtl-freeze`) shows data during a: its MISO is a flop
cleared on the edge that ends a. The front end (`keyer_front`) is the same
circuit. The front end's model took the first sentence (0 during a).
**Decision:** 10.1 says what the frozen hardware does: data up to and
including the acting cycle, 0 from the cycle after (SEMANTICS 0.6.1). The
front end's model changes to match, by the golden-model subagent. Why this
way: the tile cannot change, so the other reading would leave every tile
outside the spec; a compliant host never samples MISO in cycle a (CS_n has
been high on the pad for two cycles), so nothing a host sees differs. At N
<= 7 no front-end byte has bit 7 set, so only an N = 8 build can show the
difference; an N = 8 lockstep reading OWN with bit 7 set covers it.
Rejected: gating the front end's MISO with the synchronised CS_n (the RTL
would then differ from every tile, for a cycle no host samples).

## D-068 addendum, 2026-12-16 Claude, under Ahan's D-068: the second try

Run 49688109553 (tile 1's SRAM moved to x 273.12) is green except max slew
7 and max cap 3. The move went the wrong way: the final DEF puts tile 1's
logic at a median x of 1010 um (986 um in run 49663652464, with the SRAM
at the other end), so the placer does not follow the SRAM; 30 signal pins
do not pull 4,000 cells. The cause fix is the SRAM under the logic:
x = 3.36 + 44.96 * 20 = 902.56 (on the stripe grid), pins near x 1020.
Placement regions are not used yet: the logic's position has been stable
across both runs, and a region is a bigger change to the flow.

Tile 0's `A_DOUT[5]` (67.7 fF, limit 64) is the same mechanism D-043 and
D-053 chased with the post-placement cap margin (20, 30, 40%): placement
estimates miss the routed load. Ahan's D-068 point 2: buffering, not
placement. Chosen: `RUN_POST_GRT_DESIGN_REPAIR` with 30% slew and cap
margins, a resizer pass on global-route parasitics. Rejected: a fourth
margin bump (it has failed three times), `DESIGN_REPAIR_MAX_WIRE_LENGTH`
(repeaters on every long net, not only the violators) and a buffer cell in
the RTL (technology cells do not belong in `src/`). Risk: LibreLane marks
the step experimental ("may result in hangs and/or extended run times");
the run time is watched against the 6-hour limit.

`info.yaml` `clock_hz` goes to 60000000 in the same commit (Ahan,
2026-12-16), so the run used as merge evidence carries it.

## D-071 2026-12-15 Ahan, recorded by Claude 2026-12-16: scope change, staged hardware growth

Replaces the session-11 scope limits (no ISA change, no bigger program
memory, no new engines) and D-056's freeze. Nothing in flight is cancelled.

**Why (Ahan):** public entries have 2 to 3 cores, 512-word or larger
memories, programmable CRC, 10BASE-T receive and up to 67% utilisation;
the post judges flexibility first, tapes out the most novel designs and
favours use of the 8x4 area (FACTS C4). The verification pipeline makes
hardware changes safe, so it is used. No other entrant's code is read or
borrowed.

**Decided:**
- N = 3 is the target, N = 2 the fallback. D-069's 65% ceiling is
  dropped; the bound is the merge rule and a gds job under 5 hours.
- D-068's post-global-routing design repair is accepted if run 49701370194
  passes the whole merge rule, gl_test included (its own entry then); if
  slew or cap remain, placement regions.
- **Merge rule, every stage**, each on its own branch: setup met at all
  three corners at 60 MHz, 0 max slew, 0 max cap, gds, precheck and
  gl_test green, LVS 0, pdn_check green on that exact run, plus lockstep,
  formal and a mutation run on the changed modules. Each merge is tagged
  `keyer-s0`, `keyer-s1`, ...; the last tag that passed ships. master and
  `rtl-freeze` stay shippable. 60 MHz stays: a stage that cannot close at
  60 MHz does not merge.
- **Lineage proof:** each stage proves its changed module cycle-identical
  to the previous tag under a stated constraint (programs and host traffic
  that do not use the new feature), stated in VERIFICATION.
- SEMANTICS first, then model and RTL by separate subagents that do not
  read each other's work.
- **Stages:** 0, Keyer-N merged and tagged by 2026-12-18. 1, core v2 with
  512-word program memory (SEMANTICS 0.7), and 2, crossbar v2
  (pass-through with XOR, internal loopback), in parallel, merged by
  2026-12-23. 3, bit engine v2 (programmable CRC, 10BASE-T receive,
  stuffing select), each part dropped if not through lockstep by
  2026-12-30. RTL freeze 2027-01-03; then firmware, bench, docs, the full
  mutation campaign and the final hardening on the latest ttihp27a.
- **Firmware** fills every wait: the held-out protocol test
  (`docs/heldout.md`, pre-registered and pushed before Ahan's dice draw),
  `usb_hid_keyboard.s` after stage 1, then library growth from the pool.
- **Bench:** three runs on the FPGA build of the latest tag (three roles
  with fault injection; the USB keyboard on Ahan's Mac; the melody),
  driven by `tools/bench_multi.py`. Bench CAN at 500 kS/s is two samples
  a bit; if unreliable on the real bench, a triggered buffered capture at
  a higher rate or a slower bench CAN, without spending long on it.
- **Unattended:** sessions never stop to ask. Questions go in HANDOFF
  under "Questions for Ahan" with the default taken; a session stops only
  on a usage limit, with HANDOFF current. Two subagents at a time. A
  20-line "Status" block tops HANDOFF.
- **Cut:** no new FACTS rows except facts a stage depends on; no die art;
  no browser page.

Rejected (Ahan): keeping the session-11 limits (the design would trail
public entries on flexibility, the first judging criterion).

## D-072 2026-12-16 Claude, under D-071: stage 1 specified (SEMANTICS 0.7, 512 words)

SEMANTICS 0.7 and ISA version 4: program memory is 512 words per tile
(the PDK's `RM_IHPSG13_1P_512x16_c2_bm_bist`, FACTS I10); `PC`, `LR`,
`JMPR`, branch targets, IMEM_ADDR, and the capture and replay bases,
lengths and counts are 9 bits; `JMP`/`CALL` use 9 bits of their 11-bit
field (the encoding does not change, so existing firmware stays valid).

**Host registers.** Each keeps its 0.6.1 bytes, and the byte that sets
bits 7:0 also clears bit 8; bit 8 lives in a byte 0.6.1 ignored or did
not have (PC and IMEM_ADDR byte 1 bit 0; CAP_BUF and REP_BUF byte 2;
CR_COUNT's third read byte). So 0.6.1 host traffic gives the same state.
Rejected: a separate high-address register (one more register for the
host to keep in step, and a 0.6.1 host would leave it stale); widening
byte 1 of CAP_BUF to carry bit 8 of the base (changes what 0.6.1 traffic
writes).

**Lineage constraint** (SEMANTICS 17): programs and host traffic in words
0 to 255, at most two bytes read from CAP_BUF, REP_BUF and CR_COUNT, and
not the ISA version byte of ID. The proof is a Yosys equivalence check of
the 0.7 tile against `keyer-s0`'s under those assumptions.

**Timing.** The slow-corner worst path starts at the SRAM (run
49688109553: +2.997 ns at 60 MHz); the 512 x 16's clock to data out is
1.25 ns longer at the slow corner (FACTS I10), leaving about +1.7 ns
before the 9-bit PC's own cost. If stage 1 cannot close at 60 MHz it does
not merge (D-071).

**Capture depth** doubles: up to 511 entries in the 512-word memory
(`docs/CAPTURE.md` to say so with the stage).

## D-073 2026-12-16 Claude, under D-071: stage 2 specified (SEMANTICS 0.8, crossbar v2)

Section 18. **PASS (0x74)**, one byte per output pin in OWN's order: enable,
XOR and a source input pin 0-15. A passed-through pin is driven push-pull
with the source pad delayed by exactly two cycles (the crossbar's own
two-flop synchroniser, the latency of 5.2), XORed with its exclusive
owner's output bit when XOR is set. **LOOP (0x75)**, one byte per input pin
`ui[3..7]`: when enabled, every tile receives a chosen `uo` output in place
of that pad, through its own synchroniser. Front-end version 2. Both reset
to 0, which is section 16's crossbar.

Choices and rejected alternatives:
- The crossbar synchronises the source itself, since the tile is
  untouched (D-071) and its `level` is internal. Rejected: a combinational
  pass (an unsynchronised pad in a pad driver; no fixed latency).
- A shared pin (two or more owners) ignores PASS: a wired-AND bus must
  never be driven high (16.3). Rejected: letting PASS override sharing.
- Loopback through the free inputs `ui[3..7]` shared by every tile (5
  bytes) rather than a per-tile input map (5 N bytes), and only from `uo`
  pins: the `uio` pads are already readable by every tile (16.1).
- The XOR comes from the owning core's ordinary output bit, so fault
  injection needs no new instruction: `SET`/`CLR` at a timer-chosen cycle.

Lineage: 0.8 equals `keyer-s0` while the host never addresses 0x74/0x75
and does not read MCID's version byte (18.5).

## D-074 2026-12-16 Claude, under D-071: stage 1's lineage constraint tightened; D-072 corrected

The golden-model subagent's lineage tests (`tools/test_lineage.py`) found
four places where SEMANTICS 17's claim did not follow from its four
constraints (spec-questions Q27 to Q30), each shown by a test. Settled in
section 17: no CALL at word 255; IMEM_ADDR written again after an
IMEM_DATA transfer ending at word 255 (can.s is exactly 256 words, so this
case is real; keyerhost already does it); `base + n <= 256` with n the
entries actually used; and the MISO pad is compared only at the host's
sampling cycles (after a two-byte CAP_BUF, REP_BUF or CR_COUNT read the
falling edge loads byte 2, whose bit 7 may differ from 0.6.1's repeated
byte 0 until CS_n high). Rejected for Q29: constraining those reads to one
byte (it would exclude the host's normal two-byte reads).

D-072 said existing firmware stays valid. It was not true for
`fw/i2c_slave.s`, which formed its table address with `ADDI r3, TABLE`
(TABLE = 128, so the immediate is -128 and r3 had bit 8 set) and relied on
JMPR taking `rs[7:0]` (BUGS 103). Fixed in the firmware (`LDI r3, TABLE`;
same slots, words 0x2C to 0x2E), which passes its 36 tests on both
models. Every other fw image is the same word for word up to 255.

## D-075 2026-12-16 Claude, under D-071: stage 2's spec questions settled

From the stage-2 golden model (spec-questions Q33 to Q35, numbered after
stage 1's Q27 to Q32): 18.4's first property exempts MISO while the host
reads 0x73 to 0x75 (the version byte and the new registers' read-back
differ by design; a formal property must carry the same exemption);
"a shared pin is never driven high" is about `uio` pins only (a shared
`uo` pin is a wired-AND of levels, 16.3, and is 1 when every owner drives
1); 18.3 states that the crossbar's synchroniser takes the pads, so LOOP
of a pin passed through from the same input is not a combinational loop.
Rejected for Q33: making PASS and LOOP read 0 while disabled (hides the
stored bytes from the host for no gain).

## D-077 2026-12-16 Claude, under D-071: CAP_BUF and REP_BUF written byte by byte in 0.7

SEMANTICS 0.7's 10.3 table (D-072) writes CAP_BUF and REP_BUF byte by
byte (byte 0 base, byte 1 length, byte 2 the bit 8s). 0.6.1 wrote base and
length together when byte 1 completed (spec-questions Q17, as the frozen
RTL chose). The 0.7 model and RTL were written separately from the table
and agree on byte by byte; the stage-1 RTL subagent found the change from
0.6.1 (BUGS 105, Q36). Kept: it is what the table says, both sides
implement it, it is cheaper (no held byte, one pulse per byte), and the
only hosts (`keyerhost`, the cocotb driver) send both bytes. This reverses
Q17 for CAP_BUF and REP_BUF; CAP_CFG keeps Q17. The lineage constraint
gains the rule the proof (`formal/lineage_s1.sh`, A6) assumes: such a
write carries bytes 0 and 1 and is not made while the engine using it
runs (SEMANTICS 17.2). Rejected: restoring Q17's behaviour in 0.7 (a held
byte and a second write path, and both sides redone).

Stage 1's lineage proof: `formal/lineage_s1.sh all`, BMC 24 and
k-induction (k = 1), a full proof over all 228 flops of the 0.6.1 tile.

## D-076 2026-12-16 Claude, under D-068 and D-071: wire-length repair at 150 um

Run 49701370194 (D-068 second try) removed every max-cap violation and
five of seven slew violations; the two left are `A_REN` of each SRAM, each
driven by a `nor2_1` 170 to 250 um from the pin. D-071 says to use
placement regions if slew or cap remain. LibreLane 3.1.0rc1 has no
placement-region variable (only `IO_EXCLUDE_PIN_REGION`); a region would
need a custom OpenROAD step. Taken first, as a repair setting D-068
allows: `DESIGN_REPAIR_MAX_WIRE_LENGTH` and
`GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` = 150 um (default 0, off), so both
repairs buffer any longer wire. Rejected: registering `A_REN` in the RTL
(the tile is frozen, D-062); a larger slew margin (already 50% and 30%,
and the post-GRT pass ran and left these two). If slew remains after
this, the next step is a placement-region plugin step (`librelane_plugin_*`)
that keeps each tile's cells over its SRAM. The post-GRT repair (D-068) is
accepted once a run with it meets the whole merge rule.

## D-078 2026-12-16 Claude, under D-071: stage 2's RTL questions settled

From the crossbar v2 RTL (spec-questions Q39 to Q41, numbered after stage
1's Q36 to Q38). Q39: on a passed-through `uio` pin the XOR takes the
owner's `uio_out_k[p]`, which is 0 in open-drain mode, so SEMANTICS 18.2
now says an owner flips bits with the pin in push-pull mode (the RTL
already did this: one AND per pin). Q40: the front end decodes 0x70 to
0x77; 0x76 and 0x77 have no bytes (write ignored, read 0), the same at the
pads as not decoding them, so no change. Q41: 18.5's MCID constraint is
stated at the pins as "no rising SCK edge of the second byte", which is
what `formal/lineage_props.sv` assumes. Rejected for Q39: taking the bit
from the pin's output level whatever the mode (an open-drain owner would
then flip by releasing, which reads as a pin write the owner did not
mean as data; and it costs a mux per pin).
## D-079 2026-12-16 Claude, under D-068 and D-071: the post-GRT design repair and the wire-length limit accepted

D-071 accepts D-068's post-GRT design repair, with a DECISIONS entry, once
a run with it passes the whole merge rule. Run 49716131240 (branch
`multi`, commit 8a8981f, N = 2, `clock_hz` 60 MHz) does:
- **Timing:** setup +9.783 / +8.119 / +3.471 ns (fast / typical / slow).
- **Slew, cap and fanout:** max slew 0, max cap 0 and max fanout 0 at
  every corner.
- **Jobs:** gds (1 h 50 min), precheck and gl_test green.
- **Sign-off:** LVS 0. The 64,910 Magic items all lie inside the two
  macro boxes.
- **pdn_check 49732702839 on that run:** both nets connected, 18 shorts
  against the empty OBS rectangles, worst IR drop 0.218 mV.
- **Lockstep and formal:** check_all green (`check` 49722119881).
- **Mutation:** 49663718186 has 0 survivors in `keyer_front`,
  `keyer_xbar` and the top. `keyer_tile` is the rtl-freeze top
  byte for byte (`check_frozen`), covered by master's campaign.

Accepted, therefore:
- `RUN_POST_GRT_DESIGN_REPAIR` 1 with `GRT_DESIGN_REPAIR_MAX_SLEW_PCT` /
  `_CAP_PCT` 30 (D-068). LibreLane marks it experimental, with possible
  hangs or long runs. Here the gds job took 1 h 33 min to 2 h 29 min
  over the three runs that had it.
- D-076's 150 um wire-length limit in both repairs.

They stay in `src/config.json` for every stage. Rejected: dropping the
post-GRT repair now that the wire-length limit exists. Run 49688109553,
without either, left cap violations on the SRAM data outputs. No run has
had the wire-length limit alone, and a run to find out costs 2 h for no
gain at the merge rule.

## D-080 2026-12-16 Claude, under D-071: keyer-s0 is N = 3

D-071 says stage 0 merges the best of N = 3 (the target) and N = 2 (the
fallback) that passes the merge rule. Both pass. N = 2 passed in run
49716131240 (D-079). N = 3 passed in run 49736284785 (branch `n3`,
commit bac2338).

N = 3's result against each part of the rule:
- **Setup at three corners, 60 MHz:** +9.150 / +6.953 / +3.306 ns.
- **Slew and cap:** max slew 0 and max cap 0. Max fanout is 0 as well.
- **gds, precheck and gl_test:** green. The gds job took 2 h 41 min,
  under D-071's 5 h bound.
- **LVS:** 0. The 87,893 Magic items all lie inside the three macros.
- **pdn_check on that run:** 49767096011 green: 27 shorts against the
  empty OBS rectangles, both nets connected, worst IR drop 0.361 mV.
- **Lockstep and formal:** check_all green (`check` 49736284822 at bac2338,
  49767096123 at 03f897b). It
  includes the three-tile cocotb run and the N = 3 crossbar proofs.
- **Mutation:** 49663718186, 0 survivors in `keyer_front`, `keyer_xbar`
  and the top. N = 3 changes no RTL file from `multi`, only
  `SYNTH_PARAMETERS` and the placement in `src/config.json`.

The chip is therefore N = 3, at 67.9% utilisation (D-071 dropped D-069's
65% ceiling). master is fast-forwarded to `n3` and the commit is tagged
`keyer-s0`. The chip's N comes from `SYNTH_PARAMETERS ["NCORES=3"]`. The
RTL's default `NCORES` stays 2, which is what the cocotb tests build by
default. Changing the default would be a src change, needing another
2 h 41 min run, for an identical netlist. It waits for the next RTL change
of a stage (Questions for Ahan).

Rejected: N = 2. It has margin (42.8%) but not D-071's target.

What this means for later stages: stages 1 and 2 were hardened at N = 2
on their branches. Each must now pass the merge rule at N = 3, with this
placement, before it merges. SIZING.md estimates about 71% with both.

## D-081 2026-12-16 Claude, under D-071: no I/O pad cells in synthesis

Stage 1's first hardening run at N = 3 (49780377207, s1 at bbc431a) stopped
in `OpenROAD.GlobalPlacement` after 8 minutes: `[RSZ-2001] failed bnet
construction for _52055_/pad`. `_52055_` is a `sg13cmos5l_IOPadOut4mA`
that synthesis had used as a buffer (its `c2p` input from a logic net, its
`pad` output driving three `buf_1` inputs). LibreLane 3.1.0rc1 passes the
pad library to synthesis with the standard cells (`pyosys.py`:
`libs_synth = scl_lib_list + pad_lib_list`), so abc may pick a pad cell.
No earlier run did (keyer-s0's 49736284785 and s1's N = 2 run
49718590935 have none); this netlist is the first where abc chose one.

Decision: `EXTRA_EXCLUDED_CELLS: ["sg13cmos5l_IOPad*"]` in `src/config.json`.
LibreLane removes the matching cells from the synthesis library and
excludes them from the resizer. The pattern covers every cell of
`sg13cmos5l_io` with a logic function; the Corner and Filler cells have
none. `tools/test_config.py` checks it, and fails without the line.

Rejected:
- **Rerunning unchanged:** synthesis is deterministic, so the same netlist would stop the same way.
- **Clearing `PAD_LIBS`:** that is a PDK setting that other steps read, not ours to change.

keyer-s0 (master) is left as it is. Its netlist has no pad cell and it met
the merge rule. The line reaches master when stage 1 or stage 2 merges,
and each stage hardens with it before then.

## D-082 2026-12-16 Claude, under D-068 and D-071: stage 1 at N = 3, legaliser room

Stage 1's second N = 3 run (49792973030, with D-081) stopped in
`OpenROAD.ResizerTimingPostCTS` after 40 minutes: `[DPL-0033] detailed
placement checks failed`, one overlap (`clkbuf_leaf_602_clk_regs` on a
`mux4_1`). The hold repair inserted 5933 buffers, as keyer-s0's did (6111).
Utilisation went from 65.6% to 75.5% (keyer-s0: 59.5% to 68.5%). The
512 x 16 SRAMs are 72.56 um taller and the program memory's logic is
bigger, so stage 1 starts 6 points higher. The negotiation legaliser stalled
with 4 cells and its diamond search, at +/- 26 rows (`PL_MAX_DISPLACEMENT_Y`
100 um, the LibreLane default), placed 2 of them.

Two runs in parallel, each changing placement settings only, which D-068
and D-071 allow:
- **A, branch `s1`:** `PL_MAX_DISPLACEMENT_Y` 300, so the search reaches about 79 rows.
- **B, branch `s1-b`:** the same plus `PL_TARGET_DENSITY_PCT` 71. Global
  placement starts at 68.7% utilisation, and 71 spreads it more evenly
  before the hold buffers go in.

Stage 1 merges from whichever passes the whole merge rule; if both pass,
the one with the larger slow-corner setup slack. `s1-b` is deleted after.

Rejected:
- **A hold margin under 0.1 ns:** it would cut buffers, but it weakens the hold check at the fast corner.
- **A setup margin under 5 ns (D-051):** the placement estimates run 2.4 to 4.6 ns optimistic.
- **Moving the SRAMs:** their x stays on the PDN stripe grid that keyer-s0's pdn_check passed.
## D-083 2026-12-16 Ahan: area decides what joins at N = 3; firmware moves to its own session

Where this differs from anything earlier, this wins. Everything else in
D-071 stands. D-081 (no pad cells in synthesis) and D-082 (legaliser
room, runs A and B) are on branch `s1`.

**1. The questions in HANDOFF**
- **NCORES default:** as chosen (D-080); the RTL default stays 2.
- **Held-out pool:** as pre-registered: 45 wire-level decoders, with the stacked and measurement decoders out.
- **Stage 3 additions:** the serializer's SPI mode joins stage 3 and goes first, as 3s. CAN at 1 Mbit/s stays out.

**2. Area is the binding constraint at N = 3.** The plan changes from
"512 words everywhere, then the rest" to "the best set of features that
passes". D-082's rejections stand: the hold margin (0.1 ns) and the setup
margin (5 ns) do not change.

**3. Merge whatever passes the merge rule, in this priority.** Tags go on
in merge order.
- **a. Crossbar v2 at N = 3** (run 49780490540 on `s2`): merged as soon as it passes. It goes in every variant below.
- **b. Memory, on top of (a).**
  - First, all three tiles at 512 words, carrying over whichever of D-082's A and B legalises. Time-box 2026-12-19.
  - If crossbar v2 plus 512 x 3 has not passed by then, the hybrid: tile 0 with 512 words, tiles 1 and 2 with 256. In the hybrid:
    - The 256-word tiles must be keyer-s0's tile exactly. A proof shows the stage-1 tile with its memory parameter at 256 is equivalent to keyer-s0's tile. Tile 0 is the stage-1 tile already verified.
    - pdn_check, the floorplan, the model and the lockstep take per-tile memory sizes.
    - Time-box 2026-12-22.
  - If the hybrid does not pass either, memory stays 256 words. Stage 1 goes in the write-up as a verified option.
- **c. Stage 3,** each item its own merge, and only if the combined run passes, in this order:
  1. 3s, the SPI mode;
  2. 3b, 10BASE-T receive;
  3. 3a, programmable CRC;
  4. 3c, stuffing select.

  If area runs out, the later items are dropped.

N = 2 with everything is the last resort, used only if nothing beyond
crossbar v2 passes at N = 3. No runs go to it now.

**4. Area recovery.** Allowed, with the sign-off constraints and the hold
and setup margins unchanged:
- D-076's wire-length limit above 150 um, where slew and cap stay 0;
- placement density and legaliser settings;
- placement regions.

The HANDOFF Status block keeps one line per run: utilisation before and
after the hold repair, slow-corner setup slack, and gds time. A passing
configuration whose gds job goes over 4.5 h is flagged there.

**5. Firmware moves to a second session on branch `fw`**, whose status is
`docs/FACTORY.md`. It covers:
- the held-out test (no dice: the draw uses a public randomness beacon, which that session handles);
- library growth;
- `usb_hid_keyboard.s`.

That session does not touch `src/`, `info.yaml`, `macro/`, `src/config.json`
or HANDOFF. This session keeps:
- the hardware stages and hardening;
- the bench driver;
- the firmware a stage's own tests need (bitflip.s, i2c_meddle.s and the like).

## D-084 2026-12-16 Claude, under D-071 and D-083: keyer-s2 is crossbar v2 at N = 3

D-083 3a: crossbar v2 merges as soon as it passes at N = 3. Run
49780490540 (`s2` at 8e88ac5, keyer-s0's placement) meets each part of
the merge rule:
- **Setup at three corners, 60 MHz:** +9.127 / +6.887 / +3.100 ns.
- **Slew, cap and fanout:** 0, 0 and 0.
- **gds and precheck:** green. The gds job took 4 h 06 min with four gds
  runs on the runners, under the 5 h bound and the 4.5 h flag.
- **gl_test:** the job failed on a testbench bug (BUGS 113); the chip read
  MCID 3, which is right. `gl_rerun` 49836541008 tested the same netlist
  with the fixed testbench: 28 of 28.
- **LVS:** 0. The 87,892 Magic items all lie inside the three macros.
- **pdn_check on that run:** 49836501010 green. Worst IR drop 0.663 mV.
- **Lockstep and formal:** `check` 49780490620 at 8e88ac5 and 49830306276
  green. They include the crossbar proofs at N = 2, 3 and 8 through
  `run_pdr.sh` (BUGS 109).
- **Mutation:** 49748015805: 275 of 275 killed in `keyer_front`,
  `keyer_xbar` and the top; 4 mutants do not compile. N = 3 changes only
  `src/config.json`.

master is fast-forwarded to `s2` (`src/` as hardened) and tagged
`keyer-s2`; keyer-s1 does not exist yet. Utilisation is 62.0% before the
hold repair and 71.2% after, against keyer-s0's 59.5% and 68.5%. Stage 1
on its own went from 65.6% to 75.5%, so 512 words on all three tiles
on top of this starts near 68%. D-083 3b's time box (2026-12-19) applies.

## D-085 2026-12-16 Claude, under D-083: how the hybrid's 256-word tiles are built

D-083 3b's hybrid needs 256-word tiles that are keyer-s0's tile exactly,
with a proof that the stage-1 tile with its memory parameter at 256 is
equivalent to it. SEMANTICS 0.10 section 19 states the behaviour: a
256-word tile is the 0.6.1 tile with no constraint, MISO and ID included.

**Decision.** `keyer_tile` gains a parameter `MEM_WORDS`, 512 or 256, and
the top a parameter `MEM512` with one bit per tile. With 512 the tile
builds stage 1's datapath, unchanged. With 256 it builds keyer-s0's
modules:
- `src/keyer_s0_*.v` and `src/keyer_s0_isa.vh` are made by
  `formal/legacy_s0/make.sh`, rewritten to read tag `keyer-s0`. The script
  renames each `keyer_` to `keyer_s0_` and changes nothing else.
- `make.sh --check` keeps them byte-identical to the tag, and check_all
  runs it.

The proof is a Yosys equivalence of `keyer_tile` (MEM_WORDS 256) against
the keyer-s0 `keyer_tile`, over every output from reset, unbounded.

**One encoding table** (CLAUDE.md): `src/keyer_s0_isa.vh` is a frozen copy
of the keyer-s0 header, not a second table. `tools/keyer_isa.py` stays the
only place encodings are edited, and the copy is checked against the tag.

**Who does what** (independence, D-012):
- The `rtl` subagent writes the tile and top parameters and the
  equivalence proof.
- The `golden-model` subagent gives `keyersim_n` per-tile sizes, using the
  0.6.1 tile model (`tools/legacy/keyersim_v061.py`) for 256.
- This session writes the tests and harness (tb.v, the lockstep with
  per-tile sizes), pdn_check with two macro types, and the floorplan: the
  512 x 16 under tile 0 and two 256 x 16 under tiles 1 and 2, at keyer-s0's
  x positions.

Rejected:
- **Threading a size switch through each 0.7 change** (core, host,
  capture, imem): it is the same behaviour with a proof that is harder to
  get, and more mutants for one feature.
- **A separate top for the hybrid:** the crossbar, front end and tests
  would need copies too.

Area is the same either way, since each tile builds one datapath.
SIZING estimated stage 1's logic at 1,300 um^2 per tile, and the 256 x 16
SRAM is 72.56 um shorter. Measured at N = 3, stage 1 on all three tiles
started detailed placement 6.1 points above keyer-s0 (65.6% against 59.5%,
D-082), far more than that estimate. The hybrid's cost is to be measured,
not estimated.

## D-086 2026-12-16 Ahan: the hybrid is the main line; Magic DRC leaves the hardening job; stage 3 by evidence

Where this differs from D-083, this wins. Everything else in D-071 and
D-083 stands.

**1. Memory**
- All three tiles at 512 words is dropped, unless run A (49810209715) or
  run B (49810215431) of D-082 passes the whole merge rule. If one does,
  it gets exactly one combined run with crossbar v2, and no more.
- The hybrid is now the main line: tile 0 at 512 words, tiles 1 and 2
  keyer-s0's tile (D-085). It is hardened as soon as its RTL, model,
  equivalence proof and lockstep pass, without waiting for 12-19. Its time
  box stays 2026-12-22.

**2. Magic DRC leaves the hardening job** (`RUN_MAGIC_DRC` 0 in
`src/config.json`, as Tiny Tapeout's SRAM example does, FACTS T27).
- The post's FAQ says precheck and shuttle sign-off use KLayout DRC, and
  that Magic DRC may be non-fatal as long as every marker is inside the
  macro (FACTS C25).
- Magic runs as its own workflow on a finished run's layout, as pdn_check
  does, and "every Magic marker is inside a macro box" stays in the merge
  rule.
- Time saved: Magic DRC took 1 h 13 min 38 s in keyer-s0's run
  (49736284785) and 1 h 13 min 4 s in keyer-s2's (49780490540, 4 h 06 min
  in all). That is about 30% of a 4-hour gds job.

**3. Runner sharing:** a run used as merge evidence shares the runners
with at most one other hardening run.

**4. Stage 3 by evidence**
- 3s (the serializer's SPI mode) still goes first.
- On 2026-12-20 this session reads the failure tally at the top of
  `docs/FACTORY.md` (the firmware session's catalogue of 45 protocols).
  Of programmable CRC (3a), 10BASE-T receive (3b) and stuffing select
  (3c), the one that unlocks the most failed protocols goes next, as far
  as area allows.
- If the tally points at something else that is small (a memory or rate
  limit a cheap change fixes), it goes to Questions for Ahan with a
  default.

**5. Two sessions, no shared files.**
- The firmware session logs to `docs/FACTORY_LOG.md` (decisions F-001
  onward, bugs FB-001 onward) and `docs/FACTS_PROTOCOLS.md`. It does not
  append to DECISIONS, BUGS, WORKLOG or FACTS, which stay this session's.
- The firmware session's earlier D-081 becomes F-001. This session's
  D-081 and D-082 (on `s1`) are the only ones.

## D-087 2026-12-16 Claude, under D-083 and D-086: stage 3s specified (SEMANTICS 0.11, 15.8)

D-083 put the serializer's SPI mode first in stage 3, and D-086 kept it
there. SIZING section 5(c) sketched it: mode 3 is free, about 2 to 4 new
flops, SCK at clk / (2 T) against the firmware master's clk/20. SEMANTICS
15.8 states it. The choices:
- **Pins.** SCK on P, MOSI on N, as the line pair of modes 1 and 2. MISO
  is the input pin 11 + k (`ui[3 + k]`), so the four `k` give four
  disjoint SPI ports and MISO costs no bidirectional pin. CS_n stays a
  firmware pin, as SPI devices differ in how they want it.
- **Configuration.** The bits that mean nothing in mode 3 carry its
  settings: `stuff` is CPOL, `crc32` is CPHA, and `rxskip` is MSB-first.
  MSB-first in hardware saves a `REV8` per byte on each side at clk/2.
- **MISO timing.** The bit is the pad in the cycle of the tick after the
  sampling edge's tick, two cycles later through the synchroniser of 5.2.
  That is the last pad value before the slave's next shift edge arrives,
  for both CPHA values. It needs only `rx_pend` and a 2-bit pipe. T = 1
  works with a slave fast enough to meet one cycle; T = 2 leaves three.
- **No `rx_end` in mode 3.** Firmware knows the frame's length. The
  receive registers count bits across frames and are cleared only by
  `SERCFG`, which keeps a late last capture in its byte at T = 1.
- **Which tiles.** Only the 512-word tile has 3s. In the hybrid (D-083,
  D-085) tiles 1 and 2 must stay keyer-s0's tile exactly, so stage 3
  changes only the stage-1 tile's `keyer_ser`. With all three tiles at
  512 words every tile would have it. This is a question for Ahan, with
  that default.

Rejected:
- **A separate SPI block:** it duplicates the serializer's shift, hold and
  timer plumbing, for about 20 more flops.
- **MISO on a `uio` pin:** it uses up a bidirectional pin that a bus may
  need.
- **A programmable sample delay:** the rule above fits every T >= 2 with
  no setting, and T = 1 is a documented limit.

Lockstep and proofs come from the `rtl` and `golden-model` subagents
writing from 15.8, as every stage does.

## D-088 2026-12-16 Claude, under D-085 and D-086: the hybrid's size switch is in the top; its config

**Where the switch lives.** D-085 put a `MEM_WORDS` parameter in `keyer_tile`, with the 256-word tile as a generate branch inside it. The rtl subagent found that in Verilog-2005 any conditional block inside `keyer_tile` moves the 512-word body one level down the hierarchy. That would break every path that names it:
- `tb.v`'s `frozen.u_host`;
- the tests' `tileK.u_tile.u_imem`;
- `formal/lineage/gen.py` and `tools/mutate.py`;
- the MACROS keys.

So the top chooses per tile. A `case` generate instantiates `keyer_tile u_tile` when `MEM512[k] = 1` and `keyer_s0_tile u_tile` when it is 0, and both alternatives are named `tileK`. `keyer_tile` and its modules are byte-identical to stage 1's, so the 512-word tile needs no new proof. The gates are the same as D-085's. spec-questions Q47 has the details. Rejected: D-085's form, which would mean changing every path above for no gain in hardware.

**The 256-word tiles.**
- `src/keyer_s0_*` and `src/RM_IHPSG13_1P_256x16_c2_bm_bist.v` are written by `formal/legacy_s0/make.sh` from tag `keyer-s0`. Its `--check` mode fails on any byte that differs from the tag.
- `formal/legacy_s0/equiv.sh` proves the hybrid's tile 1 module equivalent to the tag's `keyer_tile`, unbounded: 5724 of 5724 points. Its self-test makes three one-line changes, and each fails.
- `check_all` runs both.

**The config** (src/config.json; CLAUDE.md's rule on this file):
- `SYNTH_PARAMETERS` is `["NCORES=3", "MEM512=1"]`.
- MACROS has one 512 x 16 instance (tile 0, x 138.24) and two 256 x 16 instances (tiles 1 and 2, x 812.64 and 1352.16), all at y 3.78, FS. These are keyer-s0's and keyer-s2's places.
- `RUN_MAGIC_DRC` is false, per D-086. The magic workflow checks the finished run.
- D-081 (no pad cells), D-082 A (legaliser displacement 300), D-076 (150 um wire repair) and density 74 stay as on s1.

**Lockstep.**
- `test/Makefile` `MEM512` is a decimal mask, default 255. It is passed to `tb.v` with `-Ptb.MEM512` and to the tests as `KEYER_MEM512`. A gate-level run takes it from `SYNTH_PARAMETERS`.
- `keyer_tb.Lockstep` mirrors a 256-word tile's host pulses through keyer-s0's host API, since that tile has no `pc_hi` or `buf_idx`.
- `LockstepN` builds `KeyerN(mem512=...)`.

## D-089 2026-12-16 Claude, under D-086 (the merge rule; repair settings may change with an entry): `GRT_DESIGN_REPAIR_MAX_CAP_PCT` 30 -> 40 on s3s

**What happened.** gds 49951739578 (s3s, cbbde4f) met everything in the merge rule except max cap: one violation, `tile1.u_tile.u_imem.u_sram/A_DOUT[9]`, 65.18 fF against the macro's 64 fF, at the fast and typical corners (slow corner clean). Tile 1 is keyer-s0's tile, which 3s does not touch; the hybrid's own run (49876896326) and master's (49951376913), same config, had none, so this is placement. The net carries 33.6 fF of extracted wire and six loads, two of them `buf_8` from the placement repair. After the post-route repair (D-068) the check on global-route parasitics had no cap violation, so the 30% margin (target 44.8 fF) was not reached by the estimate; detailed routing then made it 65.2.

**Decision.** The post-route repair's cap margin goes to 40% (target 38.4 fF), the value D-053 chose for the post-placement repair after the same kind of entry on the single-tile design. s3s is hardened again with it; that run is the merge evidence.

**Rejected.**
- Merging with the entry: the merge rule says 0 cap (D-071, D-083).
- A shorter wire limit (`DESIGN_REPAIR_MAX_WIRE_LENGTH` 150 -> 100): it buffers every net over 100 um in both repairs, about a thousand more buffers at 76% utilisation, against one net 1.8% over.
- Rerunning unchanged and hoping placement moves: no reason the next placement is better, and a run costs 2.5 h.

**Cost.** Some more buffers on macro outputs whose global-route estimate falls between 38.4 and 44.8 fF; the run reports the count.

## D-090 2026-12-17 Claude, under D-086 (repair settings may change with an entry): `GRT_DESIGN_REPAIR_MAX_CAP_PCT` 40 -> 60 on s3s, replacing D-089

**What happened.** gds 49979816546 (s3s, b34caea, D-089's 40%) came out the same as 49951739578 (30%), down to the slack: setup +8.956 / +6.807 / +2.789 ns, LVS 0, precheck and gl_test green, and the same one max-cap violation, `tile1.u_tile.u_imem.u_sram/A_DOUT[9]` at 67.84 fF (fast) and 65.18 fF (typical) against 64. The post-GRT repair (step 42) printed "2 capacitance violations" instead of 1 but inserted the same 1,349 buffers in 1,279 nets; the netlist after it was unchanged.

**What the probe found.** `rsz_probe` (a workflow of ours, `.github/workflows/rsz_probe.yaml` and `scripts/rsz_probe.tcl`; run 50022713100) reran `OpenROAD.RepairDesignPostGRT` on the run's own state and config, reporting the net on each corner:
- The net's loads came from the post-CTS timing repair (step 38), which upsized two placement buffers from `buf_1` to `buf_8`; nothing after it changed the net. On global-route parasitics it carries 19.6 fF of wire and 53.9 fF in all at the fast corner; detailed routing made the wire about 33.5 fF (67.84 fF in all).
- `repair_design -cap_margin 40` left the net as it was. `-cap_margin 60` put a `buf_2` (`max_cap34352`) in front of the two `buf_8` and two of the gates: 35.1 fF in all at the fast corner. The pass found 5 cap violations and inserted 151 buffers on top of the 40% pass.
- So D-089's reason was wrong. The estimate (53.9 fF) was above the 30% target (44.8 fF) and the 40% target (38.4 fF); what kept the net unrepaired is how OpenROAD applies the margin, which the log does not show. I take the measured behaviour, not a formula.

**Decision.** `GRT_DESIGN_REPAIR_MAX_CAP_PCT` 60. s3s is hardened again; that run is the merge evidence, if it passes. D-089's 40 is superseded.

**Rejected.**
- The post-placement margin (`DESIGN_REPAIR_MAX_CAP_PCT`, D-053): at that step the two loads were still `buf_1`; the `buf_8` come later, from the timing repair.
- A second post-GRT repair after the post-GRT timing repair (a `substituting_steps` entry): the timing repair after step 42 did not touch the net in either run, so the existing step at 60 covers it with no change to the flow.
- A smaller post-CTS setup margin (D-051's 5 ns, which is why the timing repair upsizes so widely): it changes every path in the design to fix one net.
- A tighter design-wide `MAX_CAPACITANCE_CONSTRAINT`: it applies to every driver.
- Merging with the violation: the merge rule says 0 cap.

**Cost.** In the probe, about 150 more buffers than at 40%; the run reports the count and the utilisation.

## D-091 2026-12-18 Ahan: Questions 1 and 2 answered; stage 3 order 3b, 3a, 3c; die art back in

Ahan's message of 2026-12-18 (session 12), in his words where it decides:

1. **Questions for Ahan 1 (stage 3 in the hybrid's 256-word tiles):** the
   default is accepted. Stage 3 changes only the 512-word tile 0; tiles 1
   and 2 stay keyer-s0's tile, proved equivalent (D-085). Firmware that
   needs SPI mode, a CRC unit or 10BASE-T receive runs on tile 0.
2. **Questions for Ahan 2 (the stale head of an outbox never pushed to,
   BUGS 123):** the default is accepted. The next SEMANTICS revision says
   in one sentence that a host read of an empty outbox before the first
   push returns an unspecified value; no reset is added.
3. **Stage 3 is decided now, not on 2026-12-20 (replaces D-086 4).** The
   FACTORY tally has no failure at all (tier 1 45 of 45, tier 2 40 of 40),
   so it cannot pick. Pick by the post instead, which names 10 Mbit
   Ethernet as a stretch goal (FACTS C7) and says the more protocol work
   the chip does itself, the better (C18; the post was fetched again on
   2026-12-18 and is byte-identical to the copy of 2026-12-11, sha256
   `44bfd723…b242`). Order: **3b** (10BASE-T receive with clock recovery,
   tile 0 only) next, then **3a** (programmable CRC) if area allows, then
   **3c** (stuffing select). Each under the full merge rule and the
   lineage proof, one evidence gds at a time.
4. **Firmware for each new feature:** a receive-and-echo test for 3b; for
   3a, a CRC-heavy firmware moved onto it with the words saved reported.
5. **Die art is back in (reverses D-071's cut).** Ahan may send his own
   image by 2026-12-22. The feasibility check (layer, room, largest size
   within density, DRC and precheck rules, the image's format and
   resolution) is done now, from fetched Tiny Tapeout sources, and the
   answer goes under Questions for Ahan. The art goes in as the last
   layout step after stage 3, as its own hardening run under the full
   merge rule, with no change to `src/*.v`. If it fails anything it is
   dropped and the last tag ships.
6. **RTL freeze 2027-01-03, unchanged.** A stage 3 item not through
   lockstep by 2026-12-30 is dropped.
7. **Pacing:** unattended as before (D-071). On "pause": let subagents
   finish within about 15 minutes or stop them and record what they were
   doing; commit and push only what passes; undo anything half-done; bring
   Status and "Resume here" current on the working branch and name it;
   stop watchers; reply starting "Safe to close".

Rejected: none offered; these are Ahan's decisions. D-086 4's date
(2026-12-20) and its rule (the tally picks) are superseded by 3.

## D-092 2026-12-18 Claude, under D-091: stage 3b specified (SEMANTICS 0.12, 15.9)

SIZING 5(a) found what 10BASE-T receive lacks at 60 MHz (T = 3 cycles a
half-bit): the Manchester receiver of 15.6 already re-times on every
mid-bit edge (so no DPLL is needed), has the 0xD5 sync hunt and the
CRC-32 residual check, but (i) its decision window at odd T gives a
bit-boundary edge no cycle of lateness, (ii) it reads P, which the
transmitter drives in mode 2's idle state, while a 10BASE-T port has
separate transmit and receive pairs, and (iii) no frame can be kept: the
host link drains one byte per 64 cycles or more against one per 48
arriving, and a thread has no data memory. SEMANTICS 0.12 section 15.9:

- **(a) Input pin.** Mode 2 receives on pin `11 + k` (`ui[3 + k]`, the
  pin mode 3 reads as MISO), with its own previous-level flop `rx_lr`.
- **(b) Window.** The reload after a mid-bit edge gains `+ (T & 1)`: at
  odd T the window ends at the first cycle past 1.5 T, so at T = 3 a
  boundary edge may be one cycle late and a mid-bit edge one cycle early
  (before: none late, two early). Even T is unchanged.
- **(c) Capture and replay group 7 is the serializer.** Capture group 7
  records each received byte as the entry `{8'h00, byte}` instead of
  delivering it to `rx_hold`, and the end of a frame disarms it, so
  `cap_w` is the frame's length; replay group 7 loads entries
  `{7'b0, mark, byte}` into the transmitter's holding register whenever it
  is empty, and flags an underrun if the transmitter runs dry while the
  replay is active. Groups 6 and 7 were pins 24 to 31, which do not exist.
  This reuses the capture writer, the replay prefetch, their bases,
  lengths, counts, status bits and the `CAPC` controls: about one new
  flop (`rx_lr`) and some muxes, against SIZING's estimate of 25 flops
  for a separate frame writer. It also lets the host send a frame from
  memory at the line rate, and works in modes 1 and 3 (an SPI read into
  memory at up to 30 MHz).
- **Lineage (17):** constraints 6 (no `SERCFG` selects mode 2 with
  `rxen`) and 7 (no capture or replay group 7). No firmware in `fw/`
  receives in mode 2 (eth_10bt_tx.s sets `rxen` 0).
- **Firmware:** `fw/eth_10bt_echo.s` receives a frame into memory, checks
  the FCS verdict, and sends it back with the preamble in front; tested on
  the model with a 10BASE-T stimulus with one-cycle edge jitter, and in
  lockstep on the RTL.

Rejected:
- **Sampling P on both clock edges** (SIZING 5(a) 1): half-cycle
  resolution (8.3 ns) for a threshold at 4.5 cycles, but a negative-edge
  flop on an asynchronous input, half-cycle paths in timing, a model that
  steps whole cycles, and a lockstep that drives inputs once a cycle and so
  could not test the gain. The re-centred window gives a guaranteed one
  cycle (16.7 ns) either way with no new flop.
- **A separate frame-to-memory writer in the serializer** (SIZING 5(a) 2):
  about 18 more flops and a second user of the free memory cycles, and it
  would still need a reader to send a frame back.
- **Storing received bytes as `SERI` instructions**, so a frame is sent
  back by calling it: it mixes data and code and needs a terminator word
  the engine would have to write.
- **Changing the mode-2 window or pin for every tile:** tiles 1 and 2
  stay keyer-s0's (D-091 1).
- **A new configuration bit to select the new window:** the eight `cfg`
  bits are all used in mode 2, and the old window at odd T has no use
  (no lateness at all for a boundary edge).

The jitter budget: FACTS E11 (unverified) has transmit jitter of 11 ns
after the twisted-pair model; one cycle at 60 MHz is 16.7 ns. The
receive-side tolerance 802.3 requires has no FACTS row (the standard is
not fetched); 15.9 states what the receiver tolerates in cycles, not a
compliance claim.

## D-094 2026-12-20 Ahan: finish 3b, one try for 3a, 3c dropped, freeze 2026-12-27, then the repo move

Ahan's message of 2026-12-20 (recorded 2026-12-21, session 13), in his
words where it decides:

1. **Order of work.** Merge master (fast-forwarded by Ahan to 3a1452f,
   the firmware session's commit, no `src/` change) into s3b and s3a
   first. Then: record magic 50564369002; read pdn_check 50564372178 (both
   jobs carried "exit code 255" under a green run: a PDK download is
   rerun, a failed check blocks the merge) and make a failed job fail the
   run; fix the mutation baseline timeout (systematic: all 15 shards of
   50219254096 failed again on Ahan's rerun) and rerun it, 0 survivors
   after review staying in the merge rule; fix check 50219809368's count
   mismatch. When those pass, **merge 3b as keyer-s4.**
2. **3a (CRC): one evidence gds only.** If it fails the merge rule, it is
   dropped. **3c is dropped.**
3. **Die art:** if Ahan's image is not in the project folder by
   2026-12-23, it is dropped.
4. **RTL freeze moves up to 2026-12-27** (from 2027-01-03, D-091 6).
   After it: the full mutation campaign on the frozen tree, then the repo
   move (5). Ahan's bench evening (2026-12-25 or 26) does not gate the
   freeze.
5. **The repo move.** Recorded now; the work starts only after the freeze.
   - Tidy the frozen tree: the process files (CLAUDE.md, HANDOFF,
     WORKLOG, PLAN, KICKOFF_PROMPT, FACTORY_LOG, `.claude/`) are kept
     locally but not tracked in the new repo; docs are grouped into
     design, verification, protocols and bench; DECISIONS, BUGS and FACTS
     are kept (trimmed).
   - Ahan creates a new public repo. Its history is built from real
     milestones: about 30 to 60 commits, each the project as it stood at
     that point, with real dates and one-line messages, and the process
     files absent from every commit. Tags keyer-s0, keyer-s1, keyer-s2,
     keyer-s3, keyer-s4 and rtl-freeze point at commits whose `src/` is
     byte-identical to the old tags.
   - The README states plainly that the repo is a cleaned-up release of a
     private development repo.
   - **Gate, before the old repo goes private:** (a) the new repo's final
     tree equals the tidied old tree, checked by one command; (b) every
     test, proof and check passes there, including those that read old
     tags; (c) hardening, precheck, gl_test, magic and pdn_check pass
     there; (d) a script finds no commit hash or run id in the docs that
     does not exist in the new repo.
   - Only after all four pass does Ahan make the old repo private.
6. **Budget: one subagent at a time** (D-071 allowed two). On "pause",
   the safe wrap-up of D-091 7, and the reply starts "Safe to close".

Rejected: none offered; these are Ahan's decisions. D-091 6's freeze date
and D-071's two subagents are superseded; D-091 3's 3c is dropped.

## D-095 2026-12-21 Ahan: two subagents; a QA session; one machine for three sessions; repo-move preparation and a day-one kit

Ahan's message of 2026-12-21 (session 13), in his words where it decides.
D-094 stands except where this changes it.

1. **Budget: two subagents at a time** until 2027-01-03 (double usage;
   replaces D-094 6's one).
2. **A QA session** starts 2026-12-21 on branch `qa`, with its own files
   `docs/QA.md`, `docs/QA_LOG.md` and `docs/NUMBERS.md`. It never edits
   `src/` or this session's files. It hunts bugs in this session's current
   candidate (the branch named in the Status block) with coverage, a cloud
   fuzz farm of three-core lockstep, and fresh red-team agents. Confirmed
   chip or spec bugs are listed under "Bugs for the hardware session" in
   `docs/QA.md` on `qa`, each with a failing test.
   - This session reads that list at least twice a day
     (`git fetch; git show origin/qa:docs/QA.md`).
   - A bug reported by **2026-12-25 23:59 UTC** is fixed before the freeze
     under the usual rules (SEMANTICS, model and RTL apart, lockstep,
     lineage, merge rule).
   - A bug reported later moves the freeze only if the fabricated chip
     would misbehave in documented use (a wrong pin level, a hang, a lost
     or corrupted byte); then the top of Status says so, with the new
     date. Anything less goes into a "Known limitations" list in the docs.
   - The Status block lists every QA bug as open, fixed or rejected, with
     the reason.
3. **One machine, three sessions.** Long jobs go to GitHub Actions where a
   workflow exists. Before a full local suite or a long formal run, check
   whether another session's is running (`pgrep -fl 'pytest|vvp|yosys|sby'`)
   and wait, or use the cloud. QA's cloud jobs are named `qa_*` and capped
   at four at a time; if an evidence gds or a mutation run is queued behind
   them, cancel them.
4. **The second subagent, in this order:**
   a. **Repo-move preparation**, so that 2026-12-27 to 12-29 is only
      execution: the script that builds the milestone history; the list of
      milestones with real dates and one-line messages, under Questions for
      Ahan for his approval; the tidy-tree layout; the four gate checks of
      D-094 5 as runnable scripts. Dry-run everything into a local scratch
      repo. Nothing new is pushed to GitHub for it yet.
   b. **Day-one kit**, before the freeze if time allows, otherwise after
      it: the demo-board path of `tools/keyerhost.py` (`BoardTransport`)
      run under MicroPython in CI against the chip model (load, selftest,
      one UART and one I2C demo), and `docs/DAY_ONE.md`: what a judge with
      the fabricated chip on a Tiny Tapeout demo board types in the first
      hour and what they should see.
5. Unchanged: rerun the mutation with the new baseline; keyer-s4 when the
   whole merge rule is met; one evidence gds for 3a; 3c dropped; die art by
   2026-12-23; RTL freeze 2026-12-27, then the full campaign and the repo
   move.

Rejected: none offered; these are Ahan's decisions.

## D-096 2026-12-21 Claude, under D-095 2: QA's H1, S1 and S2 settled in the spec (SEMANTICS 0.12.1)

QA's list ("Bugs for the hardware session", `origin/qa` docs/QA.md,
read 2026-12-21 21:45 UTC) has three items, all before the 12-25 cutoff:

1. **H1 (low): IRQEN takes effect one cycle before 10.2 says.** Both tile
   kinds register `irq_en` at the end of e + 3; 10.2 puts every write's
   effect at the end of e + 4. The 256-word tile must stay keyer-s0's tile
   exactly (section 19, D-085) and keyer-s0 is hardened with this line, so
   the spec moves, not the RTL: 10.2 and 10.3 say IRQEN is registered at
   the end of e + 3. The golden model's host (`TileHost`, and the 0.6.1
   fixture's) moves with it. A host sees the difference only as `uo[1]`
   rising one cycle earlier after an IRQEN write.
2. **S1 (spec): the byte an empty outbox read returns.** Section 8 said
   "the stale head", unspecified only before the first push; the RTL
   returns the FIFO slot at the read pointer, the model the last byte
   popped. Settled as unspecified always, extending D-091 2 (Ahan chose
   "unspecified" and no reset then): no shipped firmware or host tool
   reads past LEVELS, and defining it would tie the spec to one FIFO
   implementation for no use.
3. **S2 (spec): 16.4's condition.** "Never addresses 0x70 to 0x73" missed
   PASS (0x74) and LOOP (0x75) added in 0.8; now 0x70 to 0x75, with a
   pointer to 18.4's exact condition. Section 1's `IMEM[a]` range says
   0..511 (0..255 in the 256-word tile).

No `src/` change, so no hardening run. Rejected: moving the RTL to e + 4
for H1 (it would break the 256-word tile's identity with keyer-s0 and need
a new hardening run for no user-visible gain); defining S1 as the RTL's
read-pointer slot (the model would have to copy an implementation detail
of `keyer_fifo.v`, and the byte has no use).

## D-097 2026-12-21 Claude, under D-095 2 and D-071 (unattended: default taken, put to Ahan): QA's H2, H3, S3, S4, S5 settled in the spec (SEMANTICS 0.12.2)

QA's list as of `origin/qa` dff9348 (2026-12-21 22:13 UTC), before the
12-25 cutoff. In every item the two tile kinds behave the same, and the
256-word tile must stay keyer-s0's tile exactly (section 19, D-085), so
the spec states what the chip does and the model follows:

1. **H2 (low):** a read's byte index saturates at 255 (both hosts'
   `byte_idx`), where 10.4 said the pattern repeats for ever. 10.4 says so.
2. **H3 (medium):** a host PC write that lands in the cycle the other
   thread commits `START` gives one slot that evaluates the old PC's word
   with the written PC (the word for that slot is fetched during the START
   cycle, 2.1). Section 9 and 10.3 state it, and that a host should write a
   thread's PC only while no running thread can START it. **Put to Ahan
   (Questions 5)** with this default. The alternative, QA's one-mux RTL
   fix in tile 0 only, would need a new hardening run before the freeze, a
   new lineage constraint (section 17: tile 0 would differ from 0.6.1 in
   that race) and would make tile 0 behave unlike tiles 1 and 2; no
   shipped host tool or firmware writes a PC while another thread can
   START its thread.
3. **S3 (spec):** an unselected tile reads pin 10 (CS_n) as `cs_k` = 1;
   16.1's second bullet said "the actual pad level" of pins 8-15.
4. **S4 (spec):** an IMEM_DATA word is read once, at e + 4 of the command
   byte or of the previous word's high byte, both bytes from that read;
   10.2's per-byte sampling does not apply. (The chip never returns a torn
   word.)
5. **S5 (spec):** CAP_CFG is written when byte 1 completes; a write that
   ends after byte 0 changes nothing (as 0.6.1 does, which section 17
   relies on).

No `src/` change. The golden model moves for H2, H3 and S4 (golden-model
subagent, qafix-model), and QA's replays and red-team tests are the
regression checks. Rejected: RTL changes for any of the five (each would
break the 256-word tile's identity with keyer-s0 or need a new hardening
run for behaviour no documented use reaches).

## D-098 2026-12-22 Claude, under D-095 2 and D-071: QA's S6, S7, S8 and the golden model's Q49, Q50 settled in the spec (SEMANTICS 0.12.3)

QA's list as of `origin/qa` 1f605b6 (2026-12-21), before the 12-25 cutoff,
and the two questions the golden-model subagent raised while following
0.12.1 and 0.12.2 (`docs/spec-questions.md` Q49, Q50). Each is a place
where the spec was silent or contradicted itself and both tile kinds
already do one thing, so, as in D-096 and D-097, the spec states it:

1. **S6 (spec):** bit 3 of the CAP_CFG and REP_CFG group bytes is not
   stored and reads 0 (10.4). BUGS 146.
2. **S7 (spec):** section 9's "the very next cycle" after `START`, and
   16.2's synchronised start, now point at 2.1: when an engine used the
   START cycle's fetch, the started thread first executes two cycles later.
   BUGS 147.
3. **S8 (spec):** an ARM with `cap_len = 0` gives `cap_armed` 0 and
   `cap_done` 1 at the end of its cycle (14.2, 14.4 already said "done at
   once"); after a finished capture it does not clear `cap_done`. BUGS 148.
4. **Q49:** section 19 said the 256-word tile follows sections 1 to 15 "as
   they read at" keyer-s0, whose 10.2 put an IRQEN write at e + 4; 0.12.1
   to 0.12.3 state what both tile kinds do. Section 19 now says those
   statements hold for that tile too (they describe keyer-s0's tile as
   built), and its read-pattern bullet names period 4 and the saturation.
5. **Q50:** an IMEM_DATA read advances the address when each high byte
   completes (e + 3) if both threads are stopped in that cycle; the word
   read at that byte's e + 4 is the one at the advanced address; after n
   words the address is start + n. Taken from the RTL (`keyer_host.v`,
   `keyer_s0_host.v`: `imem_allowed` is both threads stopped). The model's
   choice (Q50: advance at e + 4, read of address + 1) gives the same
   bytes and address; the golden model is to check its condition for a
   thread running in that cycle against the new text.

No `src/` change. The model already agrees on S6 (QA: no divergence) and
is checked on S7, S8 and Q50 by the golden-model subagent; QA's red-team
tests 7 and 9 are the regression checks. Rejected: RTL changes (each would
break the 256-word tile's identity with keyer-s0, D-085, for behaviour no
shipped host tool or firmware reaches).

## D-099 2026-12-22 Claude, under D-071: the IMEM_DATA write condition is tested at e + 3 (spec question Q51)

10.3 wrote an IMEM_DATA pair "if both threads were stopped when the pair
completed"; 10.2 says a byte completes in e + 3, and the model had tested
the threads at e + 4 (Q26 (a)). Both hosts in the RTL (`keyer_host.v`,
`keyer_s0_host.v`) raise the write in the cycle the high byte completes,
gated by `imem_allowed` (both threads stopped) in that cycle, the same rule
as D-098 5 for reads. 10.3 now says e + 3, and the model follows
(qafix-model 2bc1dc9, BUGS 150). Rejected: e + 4 in the spec (an RTL
change in the 256-word tile, which must stay keyer-s0's, D-085). The two
differ only when a thread stops at the end of e + 3 of the high byte.

## D-100 2026-12-22 Ahan: H3 fixed in the RTL; the other QA answers accepted; a rule for later findings; order to the freeze; docs truth pass

1. **H3 (a host PC write racing START) is fixed in the RTL**, not the
   spec: the chip runs one instruction at the old PC and skips the one at
   the new PC, which a user would call wrong. D-097 2's default is
   reversed.
   - SEMANTICS: a started thread executes from its PC as written,
     including a host write that lands in the START cycle; the 0.12.x
     text describing the race goes. The model returns to that rule.
   - RTL: the smallest change that makes the rule true, in
     `keyer_core.v` and in the keyer-s0 copy, so all three tiles behave
     the same. **This amends D-085:** tiles 1 and 2 are keyer-s0's tile
     plus this one fix, and the equivalence proof against tag `keyer-s0`
     takes one stated assumption: no host PC write lands in the cycle the
     other thread commits START on that thread.
   - The usual rules: model and RTL apart, lockstep, formal, lineage with
     the constraint stated, mutation on the changed modules (the s0 core
     included, no longer byte-identical), one evidence gds, magic,
     pdn_check, gl_test; its own tag. QA's `h3_pc_start_race.json` and red
     team 5's test pass against the restored text.
2. **The other ten** (H1, H2, S1 to S8): the spec answers (D-096 to D-099)
   are accepted. H2a (the index saturates at 254) and S9 (further write
   bytes ignored) are fixed in the spec (0.12.4) and H2a in the model.
3. **Rule for later QA findings:** change the RTL when the chip does
   something a user of the documented chip would call wrong; change the
   spec when it was silent, contradicted itself, or the difference cannot
   be seen by firmware or a host. Each resolution says which and why.
4. **Order:** (a) merge keyer-s4 when its check and mutation are green,
   then qafix and dayone; (b) start 3a's one evidence gds right after and
   build the H3 fix meanwhile; (c) the H3 fix goes on top of master as it
   then is (keyer-s4, or keyer-s4 plus 3a); it is the last RTL change and
   its evidence gds is the freeze candidate; (d) 3a is merged by
   2026-12-25 or dropped, and H3 has priority over it for runners and
   attention; (e) freeze 2026-12-27; if H3 has not passed by then the
   freeze moves a day at a time, to 12-29 at the latest, stated at the top
   of Status.
5. **Docs truth pass** (second subagent): README.md, docs/info.md (the
   Tiny Tapeout datasheet, rewritten for today's chip), docs/VERIFICATION.md
   and docs/SUBMISSION.md brought in line with the chip as it is, every
   number from a reproducer in QA's docs/NUMBERS.md; VERIFICATION gains a
   table "QA findings and how each was resolved" (H1 to H3, H2a, S1 to
   S9), with QA's wording notes. Docs branch, no `src/` change.
6. The repo-move milestone list goes under Questions for Ahan now (docs
   only), for approval before 12-27.
7. **Runners:** this session's evidence runs (gds, mutation, check on a
   merge candidate) first, then the firmware session's CI, then QA's farm;
   cancel `qa_*` runs that ours queue behind. `[skip ci]` on docs-only
   pushes.
8. No new features from here. Die art is dropped on 12-23 if no image has
   arrived.

Rejected (by Ahan): H3 as a spec statement (D-097 2's default).

## D-101 2026-12-22 Ahan: the watcher, 3a dropped, an early freeze on H3, keytiming T1 and T2, the README, the repo move approved

1. **The silent watcher.** The background watcher on eight runs never
   fired in over 10 hours. The eight runs are read directly with
   `gh run view`, the results go in HANDOFF, and the cause goes in BUGS
   (row 160: zsh passed the eight ids to `gh` as one argument, `gh`
   answered 404, and `2>/dev/null` hid it). That pattern is not reused.
   Results as read at 19:42 UTC:
   - integ check 51012040872: success;
   - 3a gds 51012175389: success;
   - 3a check 51012175450: failure;
   - master check 51011337720 and gds 51011337558: success;
   - h3 gds 51012864700 and check 51012864666: success;
   - h3 mutation 51012965098: cancelled. Shards 1, 6 and 15 stopped at
     300 minutes, leaving 20 mutants without a result, and 63 of 1,300
     survived (7 in keyer_core.v, 56 in keyer_s0_core.v).
2. **3a (the CRC unit) is dropped.** Its check 51012175450 failed at
   `scripts/check_all.sh`, step "Verilator lint": `-Wall` reports
   UNOPTFLAT (circular combinational logic) on `keyer_crc.v:37` `chain`,
   in the default and the hybrid build. No retry and no further runs on
   s3a. D-100 4d's alternative (merge by 12-25) does not happen, and no
   tag is used for it.
3. **Early freeze.**
   - If integ's check 51012040872 is green, master fast-forwards to integ.
   - The freeze is then the H3 commit as soon as its mutation run
     (51012965098) has 0 survivors after review and QA's gate passes on
     it. It does not wait for 12-27.
   - Tag it, write the frozen commit in HANDOFF's status block so QA and
     the firmware session test that tree, then run the full mutation
     campaign.
   - No new features. Die art is dropped unless an image is in the
     project folder by the end of 12-23.
4. **Before the repo move, tools and spec only (no `src/`):**
   - Fix QA's T1 and T2 in `tools/keytiming.py`, with QA's reproducers as
     tests:
     - T1: follow every table entry a computed jump can reach, and fail
       the program where the targets cannot be bounded;
     - T2: every address a thread can start at is an entry with unknown
       registers.
   - Run the checker over every program in `fw/` and list any that now
     fail, for the firmware session.
   - S10: one sentence in SEMANTICS that a host may send PC byte 1 to a
     256-word tile and the tile ignores it.
5. **README**, on the frozen tree, for the new repo. Everything below the
   first paragraph is rewritten for a judge's first screen:
   - "Keyer in one minute": three cores, the crossbar with pass-through
     and bit flips, capture and replay, the serializer and its fast SPI
     mode, 10BASE-T receive, 60 MHz, utilisation;
   - then how to try it, the results, and a Limitations section that
     says plainly what has not been done.
   - Every number comes from NUMBERS.md.
   - Marked placeholders for the first paragraph and for the account of
     how the project was made, including AI use: Ahan writes both.
6. **Repo move approved.** The milestone list and the defaults for Q1 to
   Q9 are approved, with these changes and conditions:
   - Row 46 is dropped (no keyer-s5 for 3a), and the H3 fix is keyer-s5.
   - Near the top, the new README says "This repository is a cleaned-up
     release of a private development repository."
   - Commit dates, authors and messages are exactly what MILESTONES.md
     says.
   - Nothing in the new repo claims evidence that only the old repo can
     show.
   - Claude does not create the new repo, rename the old one or change
     visibility. It stops when the four gates pass and gives Ahan the
     steps.
   - The move happens only on a day Ahan is home: through 12-29, or 01-01
     to 01-03.

Rejected (by Ahan): retrying 3a; waiting for 12-27 to freeze once H3
has passed.

## D-102 2026-12-22 Ahan: Published docs describe Keyer on its own terms; credits for reused work stay

## D-103 2026-12-22 Claude, under D-101 4 and D-071: what keytiming's T1 and T2 rules mean exactly

- **Thread entries (T2, BUGS 163):** word 0 and every label no
  instruction refers to, fallen into or not. Each is analysed on its own
  from an unknown state (registers, flags, LR, timer period), and an
  anchor's verdict is the worst over the entries that reach it. One merged
  state was rejected: it loses the period word 0 sets, so a late `WAITD`
  would read `period?` instead of a fault.
- **Computed jumps (T1, BUGS 162):** a second analysis proves the values a
  `JMPR` register can hold from every entry (`ANDI` masks, `CMPI` and a
  branch, an `RDLR`-saved LR returning to its own callers). The jump is
  bounded when that set has at most 256 values and each one is an
  instruction of the program. Otherwise it is a fault, which a `; timing:`
  reason on the `JMPR` line waives. QA's "up to the next label" bound was
  rejected because it misses QA's own reproducer, where the late path
  starts two words past a label.
- **State cap:** after 256 states at one address, registers seen with more
  than 16 values there become unknown, and loop counters stay known.
  `usb_power_delivery.s` passed the 400,000-state limit without it.
- **Firmware:** three programs now fail with a `JMPR` fault and go to the
  firmware session: `i2c_slave.s:194`, `usb_hid_keyboard.s:372`, and
  `usb_ls_device.s:217` and `:320`. They are marked xfail in
  `tools/test_keytiming.py` `PENDING`; each row goes when its file gets a
  `; timing:` reason or a fix. QA had found no verdict change with its
  scratch patches; with these rules there are ten changed runs over 379.

Rejected: QA's next-label bound (above).

## D-104 2026-12-23 Ahan: evidence and presentation on the frozen chip

The chip stays frozen at `keyer-s5`; no hardware changes. In this order,
once the full mutation campaign is read:

1. **Netlist equals RTL.** A formal equivalence check proves the hardened
   gate-level netlist of the freeze's layout run (51012864700) equivalent
   to the frozen RTL, the SRAM macros as black boxes and every flop
   paired. A few bugs planted in the netlist show that the check catches
   them. A workflow reruns it after any gds.
2. **Gate-level coverage.** Today 35 of 102 cocotb tests run on the
   netlist. The whole suite runs on it, and the tests that cannot are
   named with the reason. Timing simulation with the layout's SDF at the
   three corners runs for a subset covering each tile, the crossbar, the
   serializer and capture. The counts are reported.
3. **One front page,** as part of the repo-move tidy. One branch holds
   everything a judge needs: the README, the docs, and the quickstart,
   site and playground from `fw`. The README states the headline numbers
   at the top; no placeholders except Ahan's two marked sections; every
   `[re-count]` replaced with QA's recounted value. The contradictions are
   fixed: documents saying no board has run the design while BENCH.md
   records runs; the README's "No CRC hardware" against the serializer's
   CRC-5/16/32; isa.md's "draft, not yet frozen" heading. Internal ids
   (D-, F-, BUGS numbers, stage names) stay out of the README, info.md and
   the pages a judge reads first. A new page, `docs/EVIDENCE.md`, lists
   each claim, its number, and the command or workflow that checks it.
4. **Then the repo move** as already approved (D-101 6).

Heavy runs on GitHub; small pushed steps; HANDOFF's status current.

Rejected (by Ahan): any hardware change after the freeze.

## D-105 2026-12-23 Claude, under D-104 1 and D-071: how the netlist equivalence check (`formal/lec/`) reads the two designs

- **Gold side:** Yosys's own reading of `src/` (`proc`, `fsm`, memory
  mapping, techmap) with the chip's parameters is trusted. The one
  transformation synthesis made that the gold side must copy, the
  serializer's one-hot `tx_state` recoding, is proved separately on the
  whole RTL (step 2b). Rejected: a second, independent RTL front end; no
  free one reads this Verilog subset at this size.
- **RTL `x`** (a register a branch leaves unassigned) is a don't-care, as
  synthesis read it (`equiv_simple -undef`); inputs are forced defined.
- **The 160 flops synthesis merged** (pad synchronizers sampling the same
  pad at the same depth) are proved to load the same next value as the
  flop they were merged into, not to be equal before the first clock edge
  after reset; none has a reset and none drives an output before it has
  been clocked.
- **When it runs:** after every successful `gds` (workflow `lec`, from
  master), and by hand (`gds_run` input) on the run that is submitted, as
  part of the pre-submission checks.

## D-106 2026-12-23 Claude, under D-104 2 and D-071: how the suite runs on the netlist, and the timing simulation

- **Pads-only lockstep at gate level.** The netlist has no RTL names, so a
  lockstep test there compares all 24 output pads with the pin-level chip
  model every cycle, and at the end of each firmware test reads CTRL,
  STAT, both PCs, LEVELS and PINOUT over SPI under the same comparison
  (`test/keyer_tb.py` `PadLockstep`; `make KEYER_PADS_ONLY=1` runs it on
  RTL). This sees less than RTL lockstep: registers, flags and FIFO
  contents never brought to a pad are not compared. RTL runs keep the
  internal comparison, so nothing is checked less than before. 109 of
  111 tests run on the netlist; `test_x2_loop_every_j_and_q` (reads tile
  inputs no pad shows) and `test_n8_miso_in_the_cycle_that_acts_on_csn_high`
  (an eight-tile build) cannot. Rejected: probing netlist nets by name
  (hardening renames and merges them; D-105's pairing is the place for
  that).
- **Timing simulation.** Icarus's `$sdf_annotate` cannot read this
  netlist's SDF (FACTS V3), so `test/sdf_delays.py` writes the layout's
  SDF cell and wire delays into the netlist as delays, per corner (fast
  min, typical typ, slow max). Icarus runs no timing checks, so a late
  path shows as a wrong pad value. The clock reaching the flops is a
  delayed copy of the test clock, the delay chosen per corner to give
  input and output pad paths equal margin; the simulation cannot apply
  the constraints' 3.333 ns pad budgets on both sides at once. Thirteen
  tests per corner cover tile 0, tiles 1-2, the crossbar, the serializer
  and capture/replay. Rejected: a commercial simulator (none available);
  the whole suite with delays (days of runner time).
## D-107 2026-12-23 Claude, under D-031 and D-104: a mutant whose design does not compile is `invalid` when a table says why

D-031 counts a mutant that does not compile as an `error`, never killed,
and the report fails while any error remains. The freeze campaign has
three such mutants that are not the tool's fault: the three mutations of
the tile-generate guard `(NCORES > K)` (`top-1d19c585`, `top-b7a01afc`,
`top-c3aabb30`) generate a tile slot K >= NCORES wired to part-selects
outside the tile buses, which Icarus refuses and Verilator `-Wall` fails
(`SELRANGE`) for every NCORES below 8, the chip's 3 included. They are a
design outside the project's Verilog subset, not a fault a test could
see. So `tools/mutate.py report` counts an `error` row as `invalid` when
its note begins "does not compile" and `tools/mutate_invalid.md` lists its
id with the compiler's message and the reason; `invalid` is outside the
score (neither killed nor survived) and is not a remaining error. A
listed mutant that compiles, or fails for any other reason, stays an
error, and `tools/test_mutate.py` compiles every listed mutant and fails
if one compiles. In the same change the report fails when a mutant a
check killed is listed as equivalent or invalid (BUGS 177). Rejected:
counting every compile failure as invalid without review (BUGS 122 was a
compile failure caused by the tool); counting them as killed (D-031);
removing the guard line from mutation (the `MEM512[K]` half of the same
line gives a mutant a test kills, `top-bed9e412`).

## D-108 2026-12-23 Ahan: the independent review's findings on the front page

A separate review session read the frozen chip and the documents
(`docs/REVIEW.md` on branch `review`, not merged).

1. Part 4 lists 41 findings in the README draft, `docs/info.md`,
   `docs/isa.md` and the quickstart. Each is checked against the chip and
   every one that is right is fixed, as part of the front-page work
   (D-104 3). Named: `info.yaml`'s description still says a two-thread
   CPU; info.md claims CAN error counters and bus-off that `fw/can.s`
   lists as not implemented; info.md says pass-through inversion can NACK
   an I2C byte while `docs/faults.md` says pass-through cannot sit in-line
   on I2C; the README draft says "No CRC hardware" though the serializer
   has CRC-5, CRC-16 and CRC-32. A wrong claim is removed, not softened.
   Findings in the firmware session's files go in HANDOFF for that
   session. `info.yaml`'s description text is corrected in the new
   repository before its layout run: text only, with nothing else in
   `info.yaml`, `src/` or `macro/` changed.
2. Part 3b measured how much clock offset the serializer's receivers
   tolerate. It becomes evidence: a test that reproduces each figure on
   the frozen RTL, and the standards' requirements fetched into FACTS
   with their sources, not from memory. If the figures hold, one line
   goes in the README's results.
3. No hardware change is adopted from the review. The chip stays
   `keyer-s5`.

Rejected (by Ahan): merging the `review` branch; adopting any of the
review's hardware candidates (parts 1, 3 and the one-more-layout-run
list).

## D-109 2026-12-23 Ahan: the timing theorem on the submission branch

A separate session proved Keyer's timing theorem on the frozen RTL (branch
`proof`, cut from `keyer-s5`; nothing under `src/`, `info.yaml` or `macro/`
changed): `formal/timing/` and `docs/PROOFS.md`.

1. `formal/timing/` and `docs/PROOFS.md` come onto the submission branch
   (master) as part of the front-page work. `python3 formal/timing/run.py`
   and `run.py --bugs` are rerun by this session and the results recorded.
2. A workflow reruns both on every push that touches `src/` or `formal/`.
3. The README and `docs/EVIDENCE.md` state the result in two or three
   plain sentences near the top, with the command, and say exactly what
   PROOFS.md says about its limits: each part is machine-proved for every
   program and every depth on both tile kinds; the step from the parts to
   the theorem is a written argument; values, the crossbar, the
   serializer's own pin timing, the SRAM macro and silicon are not
   covered by it.
4. The per-program trial is mentioned only as it is: three programs proved
   never late for every input, as a demonstration of the method. No claim
   about the rest of the catalogue.
5. No hardware change. The chip stays `keyer-s5`.

Taken by this session (no question): the workflow proves the pushed
commit's `src/` (`REF=HEAD`), which is the tag's while the chip is frozen;
`trial.sh` reads `fw/` of the checkout (the three programs equal c622f4d's)
instead of a branch `fw` the new repository will not have; PROOFS.md's
progress table and its notes about branches and the hardware session's
files are reworded for a reader of the submission, its results and limits
unchanged.

Ruled out by points 4 and 5: any claim about the catalogue beyond the
three trial programs; a hardware change.

## D-110 2026-12-24 Ahan: QA's red teams 13 to 15 (evidence, not the chip); the move on 12-28

QA's red teams found holes in the evidence, not the chip (docs/QA.md on
branch `qa`: P1, P2, P3, C1 to C4, red teams 13 to 15). Nothing under
`src/` or `macro/` changes.

1. P2, `formal/lec`: it must reject all seven of QA's planted wrong
   designs; then it is rerun on the freeze's netlist.
2. P1, `formal/timing`: the proofs are strengthened so that QA's 10 missed
   bugs are caught, starting with the pin edge one cycle late. Where a part
   cannot be closed, PROOFS.md's claim is narrowed.
3. P3, gl_full and the SDF checks: a failure fails the step. The gaps red
   team 15 lists are fixed, the runs repeated, and the report says whether
   the earlier results still hold.
4. QA's planted designs become permanent controls in the workflows.
5. First, on 2026-12-24: until each is fixed, README, `docs/EVIDENCE.md`
   and `docs/PROOFS.md` claim only what is shown. Then C1 to C4.
6. QA is asked to re-check, through HANDOFF.

Before the move, by 12-28: branch `fw` merged once its fixes for QA's F1
to F11 are in; branch `learn` merged once its run of the 20 is finished
and written up, whatever the result; the bench results of 12-25 or 12-26
added. Then one more dry run on that tree with all four gates, and the
exact GitHub steps to Ahan. The move is planned for 12-28, 12-29 at the
latest, and does not start before Ahan says go.

Supersedes: the "Not yet" of 2026-12-24 in HANDOFF (same day).

## D-111 2026-12-26 Ahan: work in rounds until stopped; the SDF extension; learn merged as written

Ahan's order of 2026-12-26: work in rounds, commit and push at the end of
every round, no hardware changes, no questions (take the safer choice,
record it here, go on). Round 1 is D-110's rest: the three reruns read and
the docs updated, QA told exactly what to re-check, branch `learn` merged
with its result as written (8 of 20, the dcf77 re-run and the morse and
gray notes disclosed), branch `fw` not merged (the bench still runs on it),
and a dry run of the repo move with all four gates without `fw`'s bench
results. Every later round extends the catalogue's SDF timing beyond the
pre-registered subset, in batches toward all 109, labelled as an extension;
every result goes into `docs/GL_SDF.md`, and a failure is investigated and
written up, not tuned away.

Choices taken by this session:

1. **The order of the extension is the draw's own key order** (13th
   smallest key first), so nobody picks which protocols come first.
   Rejected: shortest first, or grouped by family (both are choices).
2. **The extension runs on master's harness** (`test/sdf_delays.py`, the
   one `gl_full` uses), not on `fw`'s (`$sdf_annotate`): `fw` is not to be
   merged, and master's netlists include the SRAMs' clock-to-output delay,
   which `fw`'s had to leave out. Because the two differ, the twelve drawn
   judges run again as the last batch; their pre-registered result stays
   the one from `fw`. Rejected: copying `fw`'s harness to master (a merge
   in parts of a branch still in use).
3. **The subset is counted as twelve drawn judges.** The order says 13; the
   thirteenth is taken to be `ir_rc5`, which ran as the control. It was not
   drawn, so it is in the extension.
4. **The rules, the batches and the expectation are pushed before the first
   batch runs** (GL_SDF.md section 9).
5. **The result of the 36 pre-registered cases is written on master now**,
   from `fw`'s page and the run's own logs, because master's page said they
   had not run (BUGS 197). Only that text comes from `fw`.

## D-112 2026-12-26 QA's second round on the proofs and the netlist check: assert or refuse, not narrow

QA's red teams 18 and 19 got new wrong designs past the timing proofs
(P1b) and the netlist equivalence check (P2b) after both had been repaired
once (BUGS 201, 202). QA would close either by a stronger check or by a
narrower claim. Choices taken by this session, under D-110 ("fix the
control, not the claim") and D-111 (no questions):

1. **State the whole rule instead of adding the missed cases.** The first
   repairs each listed what had been shown wrong, and the next round wrote
   the same faults differently. So the netlist check now accepts one form
   of netlist and refuses the rest, and the pin unit is compared with a
   complete reference of SEMANTICS 5.3. Rejected: 18 more patterns, 19
   more assertions.
2. **Units replaced by free outputs** (`tile_W`, `tile_H`). It proves more
   than the frozen units need and is fast; with every unit frozen, PDR gave
   QA no verdict on one of these bugs. Rejected: assumptions about the
   replaced units.
3. **The netlist check refuses constants and `assign`** although either
   can be right, because the freeze's netlist has none. A later layout that
   has them needs a reviewed change to `netlist_form.py`.
4. **Narrowed where nothing was proved:** the memory's address path, the
   host's reads, data on the tile's wires, `rtl_func`. They are listed in
   PROOFS.md and `formal/lec/README.md`.

No hardware change; no property was weakened to pass.

## D-113 2026-12-26 The new repository does not name the bench machine

The bench runs on `fw` keep WaveForms' status files and scripts, and with
them the home folder's path of Ahan's Mac and the serial number of the
Analog Discovery 3 (740 files, some of them compressed recordings; four
docs on `master` have the path too). Neither is evidence for anything, and
nothing in the repository reads them back. Found by the firmware session
(the path) and here (the serial number). Choice taken by this session,
under D-111 (no questions):

1. **Taken out when the new repository is built**, by one rule in the
   move's `redact.py`, on every commit of the new history: a path inside
   the project becomes relative, the rest of the home folder `~`, the
   serial number X's. The recordings' samples are not touched.
2. **The old repository is not rewritten.** Its commits are pushed, and it
   goes private after the move.
3. **The melody stays.** `flip_clean.mid`, `flip_changed.mid` and the plans
   kept with the runs are from Ahan's own final2.0.mid, which he allowed to
   be committed (FACTORY_LOG F-023 1). Checked here: the tracked file shares
   no run of 8 notes with the bought file of D-060.

Rejected: editing the files on `fw` (the firmware session's records, and the
path would stay in its history); leaving them (nobody needs them public).

## D-114 2026-12-27 `fw` is merged on a side branch first; master waits for Ahan's word on the Ethernet port

D-110 asks for `fw` on master by 12-28, once its fixes for QA's findings
are in. They are in, and every workflow is green on fw 175a365. Ahan's
later order (D-111) says not to merge `fw` while the bench is running on
it. One bench run is still open: a frame into a real Ethernet port, which
only he decides. Choice taken by this session, under D-111 (no questions):

1. **The merge is made on branch `fwmerge`**, master plus fw 175a365 with
   the conflicts resolved and the pages written, and every workflow runs
   there.
2. **It goes to master** when Ahan says the Ethernet run is skipped, or
   made (then with the firmware session's one more commit: docs, the
   recording and perhaps `tools/bench_eth60.py`), or tells either session
   to merge.
3. **The pages say what the bench did**, failed takes and the runs not
   made included, and that no frame has gone into a real Ethernet port.

Rejected: merging to master now (his last word on `fw` was not to, and
the open run is his); waiting with nothing prepared (the workflows take
about three hours, and the move is planned for 12-28 or 12-29).

## D-115 2026-12-27 `fw` goes to master at d760a1b; the dock's hardware address joins D-113's list

Ahan had the Ethernet run made on 2026-12-27 (F-029, BENCH 8.16: pass), so
D-114's reason to wait is gone: the bench is finished and the firmware
session has sent its last hash, d760a1b. Choices taken by this session,
under D-111:

1. **Branch `fwmerge` takes d760a1b in and goes to master** once its
   workflows and those of d760a1b are green.
2. **What the pages say of the Ethernet run:** transmit alone, one port,
   one run, five frames, a 100 ohm resistor in each line, not a compliant
   10BASE-T signal, receive not tried on a real port. This session read the
   recordings itself before writing it: tcpdump's five frames carry the
   staged bytes, and the AD3's TX+ line decodes to the first of them with
   its FCS right.
3. **The hardware address of the dock's Ethernet port** (FACTS_PROTOCOLS
   BE.16) is taken out in the new repository with the home folder and the
   serial number of D-113, by the same script. Nothing reads it.

## D-116 2026-12-27 A second, small `fw` merge for the link-pulse run (BENCH 8.17)

After D-115 the firmware session made one more run on Ahan's word that
evening ("run everything u need to now", F-030) and committed it to `fw`:
ed0e3ea and 965e43a, tools, docs and recordings only. Choices taken by this
session, under D-111:

1. **The merge of d760a1b (620cba2) is not held up for it.** It goes to
   master as soon as its own workflows are green.
2. **965e43a follows as its own merge**, built on branch `fwmerge2`, to
   master once its workflows and those of 965e43a are green.
3. **What the pages say:** the pulses come 16.0002 ms apart by the AD3's
   clock, no port connected, the board's clocks not counted. EVIDENCE and
   VERIFICATION carry it; README and SUBMISSION do not change. This session
   read the three recordings itself first and got the record's times.

Rejected: adding it to `fwmerge` before the push (the three-hour `check`
would start again and master would wait for it); leaving it on `fw` (the
new repository would lack a recorded bench run).

## D-117 2026-12-27 Ahan: prepare the repo move for his review; the choices left to this session

Ahan's order (2026-12-27, 23:23), verbatim in its main parts: "The bench is
finished and taken apart. fw at 965e43a is final. No questions to me."
"Work through your 'still missing for the move' list: gl_full again, the
outside cores' cases 2 and 4, QA's files onto master, and the last dry run
with all four gates." "Prepare the move for my review. Do not create the new
repository or change any visibility." "Remove this Mac's folder path and my
username from every tracked file. Leave out the session-instruction files
(CLAUDE.md, KICKOFF_PROMPT, HANDOFF, WORKLOG). Keep DECISIONS, BUGS and both
FACTS files. Fix every link this breaks." `docs/MOVE_REVIEW.md` lists what he
decides. Choices taken by this session, the safer one each time:

1. **"My username" is the Mac's user name.** His GitHub name stays: it is in
   the top module's name, which is frozen (D-110), and in the repository's
   own address.
2. **It goes from every commit of the new history**, not only from the last
   tree, and from inside compressed recordings and the WaveForms workspaces
   too. The instrument's serial number and the dock's hardware address go
   with it, as before (D-113, D-115).
3. **QA's `docs/QA.md`, `docs/NUMBERS.md`, `tools/qa/` and `test/qa/` come
   to master as QA wrote them** (qa 44c200d, 200d947, 3d18bb4, then b5a431f; the last hash
   before the final dry run replaces it); its log `docs/QA_LOG.md` does not. Pages
   that said "on branch `qa`" name the file alone, and the site reads QA's
   figures from the tree instead of from one commit of `qa`.
4. **QA's two workflows stay on its branch.** `qa_fuzz` starts itself on a
   schedule and then again after each run; on a default branch it would use
   the new repository's runners from its first day.
5. **Everything stays on this Mac** until his go: `repomove` is not pushed.

Rejected: leaving the user name in the recordings' logs as part of the raw
record (it carries no measurement); renaming the top module (the chip is
frozen); rewriting QA's files (they are its own record).

## D-118 2026-12-28 P1b closed by cutting the claim, not by new proofs

QA's re-check of the timing proofs (qa 3d18bb4): 26 of 26 tasks pass, all 95
planted runs are caught, and two kinds of tile wiring are neither proved nor
listed: the last wires between the tile's ports and its pin unit (J), and the
strobes and ticks from the core to the serializer and capture (K). QA offered
two ways to close it: assertions there, or two lines in "Still not proved"
and the claims cut back. Taken by this session, under Ahan's "no questions":
the second. PROOFS.md lists both gaps; README and EVIDENCE say "pin unit"
where they said "pins". The frozen lines are right as written, and the
lockstep tests and the fuzz farm compare every pad in every cycle.

QA's other open rows are low and stay open, listed in docs/QA.md: F10 (the
playground's verdict on an edited program does not look at the unflipped
copy), F15 (8.5's check accepts an extra pulse on DIO 3), F36 (a division by
zero in `.equ` gives a raw traceback).

Rejected: new assertions in `formal/timing` on the day of the move (new proof
code needs its own planted bugs and a red team before a page may lean on it);
changing the assembler or the playground now (`fw` at 965e43a is final and
the move waits on a stable tree).
