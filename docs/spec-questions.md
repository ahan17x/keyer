# Open questions on docs/SEMANTICS.md

Questions found while implementing one side (model or RTL) from the
contract. Each entry says which reading the implementation chose and why.
Resolve each one by editing SEMANTICS.md (with a DECISIONS entry if behaviour
changes), then mark the entry resolved here.

## 2026-10-02 (golden model, D-018 timer)

### Q1. Does a stopped thread's timer tick?

Section 2.3, last bullet: "A thread that is not running does nothing at its
slots and holds all its state." Section 6.1: "At the end of every cycle c,
for each thread t, unless t commits `SETT` or receives a soft reset in that
cycle: ..." These conflict for `prescale` and `NOW` of a thread that is
stopped or halted.

**Chosen in `tools/keyersim.py`:** the timer ticks every cycle whether or not
the thread is running (6.1 read literally; same as the pre-D-018 timer).
It is the simplest hardware too: the counter has no run enable. Proposed
wording for 2.3: "... holds all its state except the timer, which keeps
counting (section 6.1)."

### Q2. A soft reset in the same cycle as a commit by the same thread

A CTRL write with RSTn = 1 and RUNn = 1 can assert the soft reset of a
running thread in a cycle in which that thread commits an instruction that
writes a register the reset clears (`SETT`, `SETD`, `WAITD` for the timer;
any flag-writing instruction; `CALL` for LR; `POP`/`PUSH` for the FIFOs;
the `DELAY` count). Section 3.2 says those registers "become 0" and 6.1
excludes a soft-reset cycle from the tick rule, but neither says which wins
against a same-cycle instruction write. Section 8 settles it for FIFOs only
("a push in the same cycle is lost"), and 2.3 settles it for RUN (the host
wins).

**Chosen in `tools/keyersim.py`:** the soft reset wins for every register it
clears. The model applies `Thread.soft_reset()` after `step()` for that
cycle, which is how `test/keyer_tb.py` already calls it. In hardware the
synchronous clear has priority over the load enable. Proposed wording for
3.2: "If the thread commits an instruction in the same cycle, the reset
values win for every register listed here."

### Resolutions 2026-10-02 (coordinating session)

1. Resolved as chosen: the timer ticks whether or not the thread runs.
   SEMANTICS 2.3 now says "holds all its state except the timer".
2. Resolved as chosen: the soft reset wins over a same-cycle commit for the
   state it clears; SEMANTICS 3.2 now says so.

## 2026-10-02 (RTL, D-018 timer and D-019 NTHREADS)

### Q3. The T bit on other sub-opcodes of majors C and E

`docs/isa.md` section 3 shows the `t` field in every major-C (`1100 ffff t xx
ppppp`) and major-E (`1110 rrr ffff t xxxx`) word, but SEMANTICS 7.4 gives it
a meaning only for `WT0 WT1 WTR WTF PUSH POP`. SEMANTICS 2.2 calls an
encoding undefined only when its sub-opcode is not in the table, so `SET p`
with bit 7 set, or `RDS rd` with bit 4 set, is covered by neither rule.

**Chosen in `src/keyer_core.v`:** the T bit is ignored outside the six waits;
such a word executes as its base sub-opcode (`SET`, `RDS`, ...). This needs
no decode, so it is the cheapest. The golden model must do the same, or the
random-program lockstep test must not generate these words. Proposed wording
for 7.4: "On any other sub-opcode of majors C and E the T bit is ignored."

### Q4. Status word and "the other thread" for more than two threads

SEMANTICS is two-thread. For the area-study variant (`keyer_core` with
`NTHREADS` > 2, not instantiated by the top) the RTL defines "the other
thread" of `START`, `STOP` and RDS bit 5 as thread (tid + 1) mod NTHREADS, as
the D-019 task asked, and returns the thread id in RDS bits 6 and up (bit 6
alone for two threads, bits 7:6 for four). Nothing to decide until a
four-thread ISA is on the table; recorded so the choice is not mistaken for
part of the two-thread contract.
3. Resolved as chosen: the T bit is ignored by every PIN/XFER instruction
   other than the six waits (the model's decoder already does this, since
   only those six carry a fixed T value). SEMANTICS 7.4 now says so.
4. Noted; NTHREADS > 2 is a synthesis experiment, not part of the two-thread
   contract (DECISIONS D-019).

## 2026-10-02 (golden model rewritten from SEMANTICS v0.2, D-012)

### Q5. `level2` for pins 18-23 in cycles 2 and 3

Section 5.2: "`level2(c)[p] = level(c - 2)[p]` for all 24 pins (0 for cycles
0 to 3)". For pins 18-23, `level(1)[p] = uo_out(1)[p - 16]`, which is 1 if
thread 0 commits `SET uo2` at cycle 0, so the formula gives `level2(3)[18] =
1` while the parenthesis says 0. (For pins 0-15 the two agree, since
`level` is 0 in cycles 0 and 1.)

**Chosen in `tools/keyersim.py`:** the formula: `level2` is a two-stage
delay of the whole `level` vector, reset to 0, so it is 0 in cycles 0 and 1
only. That is the simplest hardware (no special case for the uo pins).
Proposed wording: "(0 for cycles 0 and 1, and for pins 0-15 also in cycles 2
and 3)".

### Q6. Pin indices 24-31

The 5-bit pin field of majors A, C and D can name pins 24-31, which do not
exist (the assembler rejects them, but the encoding allows them). Section 5
is silent.

**Chosen in `tools/keyersim.py`:** every read of such a pin (`RDC TSTP INR
BP0 BP1` and the waits) sees 0, and every write or mode change (`SET CLR WRC
OUTR OEN OEF OD PP`) has no effect. This is the simplest hardware: the
24-bit level vector is zero-extended, and the write decoder has no case for
these indices. Proposed wording for 5.1: "Pin indices 24-31 read 0; writes to
them have no effect."

### Q7. Host RUN write in the same cycle as a core START, STOP or HALT

Section 2.3 says the host's RUN value wins for `running` when a CTRL write
and a core-initiated change land in the same cycle. It does not say what
happens to the core change's other effects in that cycle: the `DELAY` count
cleared by `STOP` (the host writes RUN = 1 for the stopped thread), the
`halted` bit cleared by `START` (the host writes RUN = 0), and the `halted`
bit set by `HALT` (the host writes RUN = 1 for the halting thread).

**Chosen in `tools/keyersim.py`:** only `running` takes the host's value.
The `DELAY` count is cleared by any stop event (the core's `STOP` included,
even though the host keeps the thread running). `halted` is cleared by
`START`, and by a host RUN = 1, which has priority over a same-cycle `HALT`.
So `HALT` + RUN = 1 gives running = 1 and halted = 0; `START` + RUN = 0 gives
running = 0 and halted = 0; `STOP` + RUN = 1 gives running = 1 and a `DELAY`
that starts over. In hardware the clears are ORs of their events and the
host's write enable has priority on `running` and `halted`. These cycles
cannot be reached from firmware alone; they need a CTRL write timed to the
cycle.

### Q8. Full and empty for a host FIFO operation in the cycle the thread uses the FIFO

Section 8 says that a push on a full FIFO and a pop on an empty FIFO are
ignored, and that a same-cycle push and pop both take effect "provided
neither is ignored". It does not say explicitly that "full" and "empty" mean
the occupancy during the cycle. The question is whether a host push into an
inbox that is full during cycle c is ignored when the thread pops it in c,
and whether a host pop of an outbox that is empty during c is ignored when
the thread pushes in c.

**Chosen in `tools/keyersim.py`:** yes, both are ignored. Full and empty
are the registered occupancy during the cycle (observe, then commit; this is
also what 7.3 says for the thread side). The flags need no bypass, which is
the simplest hardware. In the model, a host call between `step(c)` and
`step(c + 1)` checks the occupancy during cycle c plus its own earlier calls
in that window. Consequence for test writers: right after a step in which
the thread pushed into an empty outbox, `host_outbox_pop` returns None
although `outbox` holds the byte, so a loop `while m.threads[t].outbox:
m.host_outbox_pop(t)` must not directly follow such a step. Proposed wording
for 8: "Full and empty are the occupancy during the cycle: a push on a FIFO
that is full during cycle c is ignored even if it is popped in c, and a pop
of a FIFO that is empty during c is ignored even if it is pushed in c."

### Q9. Pad bits for `uo[0]` and `uo[1]` in the model

Section 5.1 says the pad level of `uo` is `uo_out(c)`, and 5.3 makes
`uo_out` the firmware register `uo_out[7:2]`. The physical pads `uo[0]` and
`uo[1]` carry MISO and IRQ.

**Chosen in `tools/keyersim.py`:** `Machine.pad()` returns 0 in bits 16 and
17. The model has no SPI slave, and `irq()` reports the IRQ separately.
Firmware cannot see the difference, because `level` reads 0 on pins 16 and
17. If a protocol model ever needs the IRQ pad, bit 17 should become
`irq()`.

### Resolutions 2026-10-02, second batch (coordinating session)

5. Resolved by the formula: `level2` is a two-stage delay of `level`, reset
   to 0; SEMANTICS 5.2 reworded.
6. Resolved as chosen: pin indices 24-31 are reserved, read 0 and are ignored
   by writes, waits and mode changes (SEMANTICS 5.1). The RTL aliased writes
   to 26-31 onto uo[2..7]: BUGS 15, fixed; the random lockstep test now
   generates pin indices 0-31.
7. Resolved as chosen (matches the RTL's assignment order); SEMANTICS 2.3.
8. Resolved as chosen (registered occupancy, no bypass); SEMANTICS 8.
9. Resolved as chosen: `pad()` bits 16 and 17 are 0 in the pin unit's view;
   SEMANTICS 5.1.


## 2026-10-02 (golden model, SEMANTICS v0.3 section 14: capture and replay)

### Q10. The fetch for cycle 0 and threads started before the first `step()`

Section 2.1 says the fetch is invalid in cycle 0, and v0.3 drops the
sentence that let the model equate "executes" with "running". In silicon no
thread runs during cycle 0 (`running` resets to 0), so the rule cannot be
observed there. In the model, however, a thread started by `host_run()`
before the first `step()` is running during cycle 0. The ISS tests rely on
it executing at cycle 0: `test_slot_interleave_and_instruction_cost`
expects retirements at 0, 2, 4, 6, and the timer, DELAY, synchroniser and
`test_replay_timing_and_done` tests depend on the same offset.

**Chosen in `tools/keyersim.py`:** host calls made before the first step
land at the end of a cycle -1 whose fetch is valid, so such a thread
executes at cycle 0. The lockstep harness starts threads over SPI long
after cycle 0, so it cannot see the difference. Proposed wording for 2.1:
"... and it is invalid in cycle 0 (no thread runs in cycle 0 after
`rst_n`; the model treats host calls made before its first step as
landing at the end of a cycle -1 with a valid fetch)."

### Q11. Does the head applied in cycle c count as "held" for the fetch in c? (blocks one test)

Section 14.6 fetches in a free cycle c if "fewer than two entries are held
or in flight". Under the observe-then-commit convention that is
`pf_count(c) + inflight(c) < 2`, and an entry applied in c is still held
during c. Consequence: even with every cycle free, the replay cannot apply
entries on three consecutive cycles. Two 1-cycle steps in a row (targets 1
and 1 after a longer gap) therefore underrun. `test_replay_timing_and_done`
(entries with deltas 0, 3, 1, 0, 7, all cycles free) expects gaps
3, 1, 1, 7. Under this reading it underruns. START lands at the end of
cycle 8. Entry 1 is applied at 14 with two entries held, so the fetch of
entry 3 waits until 15. Entry 2 is applied at 15, entry 3 is due at 16 but
held only from the end of 16, and the underrun comes at 17 (`rep_k = 3`).
Capture, by contrast, sustains one entry per cycle when every cycle is free,
so under this reading a recording of edges one cycle apart cannot be
replayed.

**Chosen in `tools/keyersim.py`:** the literal reading, `pf_count(c) +
inflight(c) < 2`. It is the simplest hardware: registered counts only, and
no path from the 12-bit `rep_dt == target` comparator into the memory
enable. The alternative is "fewer than two entries will be held or in
flight after this cycle's apply": `pf_count(c) - apply(c) + inflight(c) <
2`. It sustains one entry per cycle when every cycle is free, and with it
all 34 tests in `tools/test_iss.py` pass (checked on a scratch copy). In
the model it is a one-token change in `Machine._cr_cycle` (`pf_seen` becomes
`pf_seen - int(applied)`). The choice belongs in 14.6 either way, because
the RTL must make the same one.

### Q12. Capture queue full during c while an entry leaves it in c

Section 14.4: a produced entry "enters a two-entry queue unless the queue
holds two entries". It does not say whether a write of the oldest entry in
the same (free) cycle makes room.

**Chosen in `tools/keyersim.py`:** no. The queue occupancy during c decides,
as for the FIFOs in section 8, so the entry is lost and `cap_ovf` is set
even though one entry leaves at the end of c. This is the simplest hardware
(registered full flag). Proposed wording: "unless the queue holds two
entries during c (an entry written in c does not make room)".

### Q13. The prefetch word in flight when the replay starts, stops or ends

Section 14.6 says a fetched word is held from the end of the cycle after
the fetch. Section 14.5 says START empties the prefetch buffer and STOP only
clears `rep_active` and sets `rep_done`. Neither says what happens to a word
in flight. `pf_count` is compared in lockstep, so both sides must agree.

**Chosen in `tools/keyersim.py`:** START also drops a word in flight,
including one fetched in the START cycle itself by a replay that was still
active. Otherwise the restarted replay would hold a stale entry from the old
`rep_f`. STOP, underrun and the last apply do not drop it: the word still
lands at the end of the next cycle, so `pf_count` can rise by one after the
replay stopped. Its value no longer matters then, and the next START
clears it. In hardware this is the START clear having priority over the
in-flight valid bit and the buffer, with no other clear. Proposed wording
for 14.5: "START ... the prefetch buffer is emptied, including a word in
flight. STOP and the end of a replay do not affect a word in flight."

### Q14. `od_mask` seen by a replay apply in the cycle the core changes the mode

Section 14.7 applies the replay's `pinwrite` "after the core's pin command
of the same cycle". If that command is `OD p` or `PP p` on a replayed pin,
the replay's `pinwrite` could use `od_mask` during c or the value the core
just wrote.

**Chosen in `tools/keyersim.py`:** sequential composition. The replay sees
the core's new `od_mask`, `uio_out` and `uio_oe`, just as PINMODE sees the
primed values in 5.3, so `uio_out & od_mask == 0` still holds after the
cycle. Proposed wording: "applied after the core's pin command of the same
cycle (using the drive state and `od_mask` that command produced)".

### Q15. ARM with `cap_len = 0` and START with `n_rep = 0`: the other fields

Section 14.4 says ARM with `cap_len = 0` is "done at once", and 14.5 says
START with `n_rep = 0` "sets `rep_done` and leaves `rep_active` at 0". It is
not stated whether the rest of the ARM/START resets still apply, or in which
cycle "done" becomes visible.

**Chosen in `tools/keyersim.py`:** the action does everything it normally
does, except that `cap_armed <= (cap_len != 0)` and `rep_active <= (n_rep
!= 0)`, `rep_done <= (n_rep == 0)`. The general `cap_done` rule then gives
`cap_done = 1` from the cycle after the ARM cycle (disarmed, queue empty,
`cap_was_armed = 1`), and `rep_n` latches 0. In hardware the only change is
one gate on each active bit.

### Resolutions 2026-10-02, third batch (coordinating session)

10. Model convention accepted: a host call before the first `step()` lands at
    the end of a cycle -1 with a valid fetch, so the Python tests may start a
    thread at cycle 0; in silicon nothing executes in cycle 0 (2.1).
11. Resolved the other way: an entry applied in cycle c does not count
    towards the prefetch limit in c, so a fully free port replays entries
    one cycle apart (SEMANTICS 14.6).
12. Resolved symmetrically: an entry written to memory in cycle c frees its
    queue slot in c (SEMANTICS 14.4).
13. Resolved: the prefetch holds nothing while `rep_active` is 0; a word in
    flight at STOP or underrun is discarded on arrival; START empties it
    (SEMANTICS 14.6).
14. Resolved as chosen: a replay apply sees the `od_mask` the core's
    same-cycle OD/PP produced (it is applied after the core's command, 14.7).
15. Resolved as chosen: ARM with `cap_len = 0` and START with `n_rep = 0`
    perform all their other resets.


## 2026-10-02 (RTL, SEMANTICS v0.3 section 14: `src/keyer_capture.v`)

### Q16. `rep_dt` saturating at 4095 hides a late entry whose delta is 4095

Section 14.7 saturates `rep_dt` at 4095 and underruns only when
`rep_dt(c) > target`. With `target = 4095` that comparison is never true, so
an idle entry (delta 4095) that arrives late is applied as if on time. It
happens whenever the port is not free for more than 4095 cycles in the
middle of a replay (both threads running, or the host draining). Scratch
testbench: entries {0, 1}, {4095, 2}; thread 0 issues `CAPC` START, then
`START`s thread 1, and both run for about 5,000 cycles. Entry 0 is applied
at cycle 1452 and entry 1 at cycle 6597, 5,145 cycles later, with
`rep_under = 0`. With delta 100 instead, the same run underruns as it
should. This breaks the guarantee at the end of 14.7 ("entry k is applied
exactly `max(delta_k, 1)` cycles after entry k - 1 when no underrun
occurs"). Formal property C3 in `formal/capture_props.sv` is therefore
proved only for `delta < 4095`.

**Implemented in the RTL:** the literal rule (saturate at 4095, no extra
underrun), because the spec wins and the harness compares `rep_dt`.
**Proposed fix, cheapest first:** (a) no new state: also underrun when
`rep_k >= 1`, `rep_dt(c) = 4095` and no head is present (no entry can be on
time any more). This adds one AND term and sets the underrun earlier than
the current rule in starved replays. (b) One extra flop: `rep_dt` is 13
bits and saturates at 4096, so `rep_dt > target` catches it. Either makes
C3 hold for every delta.

**Update 2026-10-02:** resolved as (a) (SEMANTICS 14.7, fourth bullet). The
RTL now underruns when `rep_k >= 1`, no head is present and `rep_dt = 4095`,
and C3 is proved for every delta. In the scenario above, the late entry
now underruns in cycle 5547, entry 0 + 4095.

### Q17. Two-byte configuration registers written with fewer or more than two bytes

Section 10.3 lists CAP_CFG, CAP_BUF and REP_BUF as "bytes 0, 1" and the
model API takes them as 16-bit words. It does not say what a transaction
that ends after byte 0 does, or what bytes 2 and up do.

**Chosen in the RTL:** the register is written once, at the end of byte 1,
with `{byte 1, byte 0}` (one `*_we` pulse, landing like RUN). A transaction
that ends after byte 0 changes nothing. Bytes 2 and up are ignored, as for
CTRL. This is the cheapest version: byte 0 is held in the IMEM_DATA low-byte
register the host already has, and one write enable per register.
Proposed wording for 10.3: "bytes 0, 1 (written together when byte 1
completes; a shorter transaction has no effect, further bytes are
ignored)".

### Q18. Bit 3 of CAP_CFG byte 0 and of REP_CFG

Section 14 stores `group[2:0]` and `mask[3:0]` from bits 2:0 and 7:4, and
says the registers "read back as written" (10.4: "the bytes last
written"). Bit 3 has no field.

**Chosen in the RTL:** bit 3 is not stored and reads 0. For example, CAP_CFG
written FF A5 reads F7 A5, and REP_CFG written 3C reads 34. Storing it
would cost two flops for no function. Proposed wording for 10.4: "the
fields last written (bit 3 of CAP_CFG byte 0 and of REP_CFG reads 0)".

### Q19. What `pf_count` counts, and ARM in a cycle in which the capture records

`pf_count` is compared in lockstep. **Chosen in the RTL:** it counts entries
held in the prefetch (0..2) and does not count the word in flight. The
in-flight word is a separate one-bit register `pf_fly`, which the harness
does not probe. It is 0 whenever `rep_active` is 0, after resolution 13.

ARM landing in a cycle in which the armed engine triggers or records:
section 14.2 lists the registers that ARM resets. **Chosen in the RTL:**
only those. `cap_last` and `cap_dt` still take that cycle's trigger or
recording update (`cap_last <= s(c)`, `cap_dt <= 1` or `d + 1`), and a
queued entry still goes to memory if the cycle is free (the write happens,
then `cap_w` and the queue are reset). Gating these with ARM would cost
logic for no visible benefit. Proposed wording for 14.2: "ARM resets
exactly the registers listed; the cycle's other capture effects
(`cap_last`, `cap_dt`, a memory write) still happen."

### Q20. Replay group 4 and pins 16, 17

A replay on group 4 names pins 16-19. **Chosen in the RTL:** pins 16 and 17
(MISO, IRQ) are not written (5.3: "no effect"); 18 and 19 drive `uo[2]`,
`uo[3]`. This is the existing `pinwrite` table, stated here for
completeness; no change proposed.

### Resolutions 2026-10-02, fourth batch (coordinating session)

16. Resolved with the no-new-state fix: when `rep_k >= 1`, no head is present
    and `rep_dt = 4095`, the replay underruns (SEMANTICS 14.7, fourth
    bullet). Both model and RTL implement it; C3 then covers every delta.
17. Resolved as chosen: a two-byte register is written once, when its byte 1
    completes; a transaction ending after byte 0 changes nothing (this is
    how the model's single `host_*` call per register already behaves).
18. Resolved as chosen: unused bit 3 of CAP_CFG byte 0 and of REP_CFG reads 0.
19. Resolved as chosen: ARM resets only the registers 14.2 lists; the
    cycle's `cap_last`/`cap_dt` update and a free-cycle write still happen.
20. Noted: a replay on group 4 cannot touch pins 16 and 17 (5.3).


## 2026-10-04 (golden model, SEMANTICS v0.4 section 15: the serializer)

### Q21. Are `rx_c5ok` and `rx_cok` cleared when a frame starts?

Section 15.5 lists what a frame start writes: `rx_state rx_n rx_first
rx_ones crc5 crc_m rx_valid rx_end rx_ovr rx_serr rx_ferr`. The two CRC
verdicts are not in the list, so they keep the value of the last frame's
`end()`. Section 15.7 says "the verdict and error bits describe the last
frame that ended and stand until the next frame starts (15.5) or
`SERCFG`", which can be read as "are cleared when the next frame starts".
(The same sentence does not fit `rx_ovr` and `rx_serr` either: they are set
while a frame is in progress, so mid-frame they describe the current frame.)

**Chosen in `tools/keyersim.py`:** the register list of 15.5 as written. A
frame start does not touch `rx_c5ok` or `rx_cok`; only `end()` from DATA
and `SERCFG` write them. This is the simplest hardware (two flops written
from one place) and is invisible to firmware that reads the verdicts only
in the status `SERRX` returns at a frame end, where `end()` has just
written both. The lockstep harness does see the difference mid-frame, so
the RTL must make the same choice. Proposed wording for 15.7: "`rx_c5ok`
and `rx_cok` are written by every frame end and by `SERCFG` only; `rx_ovr`,
`rx_serr` and `rx_ferr` are cleared when a frame starts, and `rx_ovr` and
`rx_serr` are set during the frame."

### Q22. `SERRX` in the cycle the next byte completes (noted, no change proposed)

Section 15.5 decides overrun on `rx_valid(c)`. If a `SERRX` takes the held
byte in the same cycle c in which the next byte completes, `rx_valid(c)` is
1, so the new byte is lost and `rx_ovr` is set, although the holding
register is emptied in that cycle. The precedence paragraph of 15.2 relies
on this, because it keeps the two writers of `rx_valid` disjoint.

**Chosen in `tools/keyersim.py`:** the rule as written (overrun). It is
recorded here because it is easy to "fix" on one side only. Firmware has a
full byte time (8 T cycles) to read a byte, so the case is rare in practice.

(The RTL session numbered its questions independently; they are R21 to R25 below.)

## 2026-10-04 (RTL, SEMANTICS v0.4 section 15: `src/keyer_ser.v`)

Written by the rtl subagent from SEMANTICS 15 alone (the golden model was
not opened). Each question gives the reading the RTL implements; where
there was a choice it is the cheaper one in gates.

### R21. Are `rx_c5ok` and `rx_cok` cleared when a frame starts?

15.5 lists what a frame start clears: `rx_valid`, `rx_end`, `rx_ovr`,
`rx_serr`, `rx_ferr` (and it loads `crc5`, `crc_m`). The two CRC verdicts
are not in the list. 15.7 says "the verdict and error bits describe the
last frame that ended and stand until the next frame starts (15.5) or
`SERCFG`", which can be read as "the next frame start clears them".

**Chosen in the RTL:** the list of 15.5, literally: a frame start does not
touch `rx_c5ok` or `rx_cok`; they are rewritten by the next `end()` in
DATA and cleared by `SERCFG`. During a frame, `SERST` therefore shows the
previous frame's verdicts with bit 3 (in a frame) set. Clearing them
would cost two gates; no firmware pattern needs it, because a verdict is
only meaningful with `rx_end`, which the start does clear. Proposed
wording for 15.7: "The error bits (7 to 9) are cleared when a frame
starts; the verdict bits (5, 6) are written when a frame ends; all stand
until `SERCFG`."

### R22. The CRC registers while the receiver does not run

15.4 lists what a non-running receiver resets and what it keeps
(`rx_hold`, `rx_valid`, `rx_end`, the error and verdict flags); `crc5` and
`crc_m` are in neither list. **Chosen in the RTL:** they keep their values
(the transmitter still writes `crc_m` by 15.3). This is the default "a
register no rule names does not change"; stated so the model agrees.
Proposed wording for 15.4: add "`crc5` and `crc_m` are not changed by the
receiver".

### R23. "The first symbol is on the pads in the cycle after the second tick at which `tx_full` was seen" (15.3)

At the start tick `tx_full` is 1 and the start clears it; at the next tick
(the first data bit) `tx_full` is 1 only if firmware has already queued
the second byte. Read literally, "the second tick at which `tx_full` was
seen" would be later than the first data bit for a one-byte frame.
**Chosen in the RTL (rules 2 and 4 decide it anyway):** the first symbol
is on the pads in the cycle after the tick that follows the start tick,
that is T + 1 cycles after the start tick (`test/ser_unit` checks this
for every frame). Proposed wording: "the first symbol is on the pads in
the cycle after the first tick that follows the tick at which the
transmitter started (rule 2)".

### R24. An unread byte or frame end discarded by the next frame start

A frame start clears `rx_valid`, `rx_end` and `rx_ovr` (15.5). If
firmware has not taken the last byte of a frame, or its frame end, when
the next sync arrives, both disappear and no flag records it (the overrun
flag is cleared in the same step). **Chosen in the RTL:** as written. A
"lost" bit would cost one flop. Question for Ahan: is a silent loss
acceptable here (firmware that keeps up never sees it), or should a
frame start set `rx_ovr` when it clears a set `rx_valid` or `rx_end`?

### R25. A transmitter start abandons a frame being received

The receiver runs only while `tx_state = IDLE` (15.4). If firmware queues
a byte while a frame is arriving, the next tick starts the transmitter and
from the following cycle the receiver is held in hunt: the frame in
progress ends with no `end()`, so `rx_end` is not set and no verdict or
error is written. **Chosen in the RTL:** as written (half duplex). Noted
because firmware cannot tell from the status that a frame was cut off;
proposed wording for 15.4: "a frame being received when the transmitter
starts is dropped without a frame end".

## 2026-12-15 (RTL, SEMANTICS v0.6 section 16: `src/keyer_front.v`, `src/keyer_xbar.v`)

Written from SEMANTICS 16 and 10.1/10.2 (and the frozen `src/keyer_host.v`
for the SPI timing); the golden model was not opened.

### R26. Front-end reads past the listed bytes: "then 0" for every byte, or the pattern modulo its period?

16.2's table gives CORESEL "`sel`, then 0", IRQSRC "bit k ..., then 0",
OWN "`own[pin(i)]` for i = 0..13, then 0" and MCID "N, then the front-end
version (1), then 0". Section 10.4 ends: "Reading past the listed bytes
returns the pattern given by the byte index modulo its period (the
implementation indexes on the low bits of the byte count)", and the frozen
host does that (PC0 reads PC, 0, PC, 0, ...). 16.2 adopts the timing of
10.1 and 10.2 but does not say whether the 10.4 paragraph applies to the
front end's registers. **Chosen in the RTL:** the literal reading of 16.2:
every byte after the listed ones is 0 (CORESEL: sel, 0, 0, ...; MCID: N, 1,
0, 0, ...; OWN: 14 bytes, then 0). It costs nothing extra: OWN needs a byte
counter that reaches 14 anyway (writes from byte 14 on are ignored), so the
front end's counter is 4 bits saturating at 15 and every register compares
the same counter. Proposed wording for 16.2: "Bytes after the listed ones
read 0 (the 10.4 modulo rule does not apply to 0x70-0x73)".

## 2026-12-15 (golden model, SEMANTICS v0.6 section 16: Keyer-N, `tools/keyersim_n.py`)

### Q23. Front-end MISO in the cycle that acts on CS_n high

Section 10.1 (which 16.2 applies to the front end) says MISO is 0 "while
CS_n is high as seen through the synchroniser" and, in a read, "carries
data from the cycle after data byte 0 is sampled until the interface acts
on CS_n high". In the acting cycle a (pad rise + 2) the synchroniser
already shows CS_n high, so the first sentence makes MISO 0 during a; a
MISO flop cleared at the end of a (the cheapest hardware) would still show
data during a. It is visible: the SCK fall before CS_n rises samples one
more byte, whose MSB is on MISO from that fall's acting cycle + 1 until a.
**Chosen in the model:** 0 during a (the first sentence read literally:
uo[0] is gated by the synchronised CS_n). If the RTL registers MISO and
clears it at the end of a, the lockstep comparison of uo[0] differs in that
one cycle; proposed wording either way: "MISO is 0 from the cycle after
(or: in) the cycle that acts on CS_n high".

**Status (2026-12-15, session 11):** not visible at N = 2. The bit in
question is the MSB of the front-end byte after the last one read, and no
front-end byte has bit 7 set unless the chip has a tile 7 (CORESEL, OWN and
IRQSRC are tile masks; MCID's bytes are N and 1). So the Keyer-N lockstep
(`test/test_keyer_n.py`), which compares uo[0] every cycle, cannot tell
the two readings apart on the chip being built. Settle it before any N = 8
build, with a lockstep run at N = 8 that reads OWN with bit 7 set.

**Settled (2026-12-16, D-070, Ahan delegated it):** the second reading. The
front end's MISO is the same registered circuit as the frozen tile's
(`keyer_host`), which shows the data in the acting cycle and is 0 from the
cycle after; the tile is frozen, so 10.1's wording changes (SEMANTICS
0.6.1) and the front end's model follows. Checked by an N = 8 lockstep
that reads OWN with bit 7 set (`test_keyer_n.py`).

### Q24. Front-end reads past the listed bytes

The 16.2 table says CORESEL reads "`sel`, then 0", IRQSRC "..., then 0",
OWN "`own[pin(i)]` for i = 0..13, then 0", MCID "N, then the front-end
version (1), then 0". Section 10.4 says that for the tile's registers a
read past the listed bytes repeats the pattern modulo its period.
**Chosen in the model:** the 16.2 table literally: every byte after the
listed ones is 0, for as long as the read lasts (no repeat). If the RTL
indexes on the low bits of the byte count as the tile does, a read longer
than 2 bytes (CORESEL, IRQSRC, MCID) or 16 bytes (OWN) differs; proposed
wording: "then 0 for every further byte".

### Q25. Firmware pin 10 on a tile not selected

16.1 replaces a tile's `ui[2]` by cs_k = CS_n | ~sel[k] and every pin read
of pins 8-15 observes the tile's `ui` input (5.2), so a firmware read of
pin 10 (`ui2`) on a tile not selected reads 1 even while the host holds
CS_n low. **Chosen in the model:** as written. Noted only; no firmware in
`fw/` reads pin 10.

### Q26. Tile host-interface model (not a section 16 question; noted)

`keyersim.Machine` has no SPI decoder (the lockstep harness mirrors the RTL
host's pulses). For runs without the RTL, `keyersim_n.TileHost` decodes a
tile's SPI pins from sections 10.1 to 10.4 and had to choose where 10
leaves the cycle open: (a) 10.3 "if both threads were stopped when the
pair completed": taken as "during e + 4 of the high byte", the cycle the
write is asserted; (b) 10.5 says a host read uses the memory port, but not
in which cycle: taken as the cycle that samples the word's low byte, with
the address advancing at the end of e + 4 of the high byte; (c) CAP_CFG,
CAP_BUF and REP_BUF: each data byte updates its half as it lands. None of
this is compared with the RTL (the harness does not use `TileHost`).

## 2026-12-16 (golden model, SEMANTICS v0.7: 512 words, section 17 lineage)

Found while writing `tools/test_lineage.py`, which runs the 0.6.1 model
(`tools/legacy/`, unchanged copies of `multi:tools/keyersim.py` and
`keyersim_n.py`) and the 0.7 model side by side. Q27 to Q30 are places
where section 17's claim ("cycle-identical, at every pad and every
host-visible byte") does not follow from constraints 1 to 4 as written;
each has a test that shows the difference outside the proposed constraint.
None of them changes the model: it implements 2.4, 10.3, 10.4 and 14 as
written. The lineage test keeps to the proposed readings.

### Q27. A CALL at word 255

17.1 forbids every next PC of 256 or more, but `CALL` at word 255 computes
`LR <= PC + 1` = 256 in 0.7 (9 bits) and 0 in 0.6.1, and `RDLR` shows it
without a `RET` (the `RET` is already excluded). **Proposed** (and kept by
the lineage test): 17.1 adds "no `CALL` at word 255". Test:
`test_outside_the_constraint_call_at_word_255_differs_in_lr`.


**Settled 2026-12-16 (D-074):** 17.1 now excludes a CALL at word 255.

### Q28. An IMEM_DATA transfer that ends at word 255

A transfer whose last word is 255 does not run past word 255 (17.2), but
leaves the address at 256 in 0.7 and at 0 in 0.6.1 (10.3, `+ 1 mod 512`).
An IMEM_ADDR read then returns `[0x00, 0x01]` against `[0x00, 0x00]`
(contradicting 17.3's "PC0/PC1 and IMEM_ADDR reads need no constraint"),
and a further IMEM_DATA transfer without a new IMEM_ADDR write goes to
word 256 against word 0. It happens in practice: `fw/can.s` is exactly
256 words, and a 256-word `load_program` or `read_program` from 0 ends
there. **Proposed:** 17.2 adds "after an IMEM_DATA transfer that ends at
word 255, an IMEM_ADDR write comes before any IMEM_ADDR read or IMEM_DATA
transfer" (keyerhost always writes IMEM_ADDR first). Test:
`test_outside_the_constraint_imem_data_ending_at_word_255_differs_in_the_address`.


**Settled 2026-12-16 (D-074):** 17.2 now requires IMEM_ADDR to be written again after a transfer that ends at word 255, before an IMEM_ADDR read or another IMEM_DATA transfer.

### Q29. MISO after the last byte of a two-byte CAP_BUF, REP_BUF or CR_COUNT read

In SPI mode 0 SCK must be low when CS_n rises (10.1, D-047), so every read
ends with a falling SCK edge after the last byte; that edge samples the
next read byte and puts its bit 7 on MISO until the cycle that acts on
CS_n high (10.1, D-070). For a two-byte read of CAP_BUF, REP_BUF or
CR_COUNT that byte is byte 2: 0.6.1 repeats byte 0 (bit 7 = `base[7]` or
`cap_w[7]`), 0.7 returns `{6'b0, len[8], base[8]}` (bit 7 = 0). The host
receives the same bytes (it samples on rising edges), but the MISO pad
differs for a few cycles whenever byte 0 is 0x80 or more, so 17.3's "at
most two bytes" does not give "every pad". **Proposed:** keep "at most
two bytes" and state the exception in 17: "every pad except uo[0] (MISO)
from the falling SCK edge after the last data byte of a two-byte CAP_BUF,
REP_BUF or CR_COUNT read to the cycle that acts on CS_n high". For the
Yosys equivalence proof the alternative is "at most one byte" or masking
MISO in that window. The lineage test compares every pad in every cycle
and so keeps byte 0 of such reads below 0x80; the difference is
`test_two_byte_read_differs_on_miso_after_the_last_byte_only`, which also
checks that nothing else differs.


**Settled 2026-12-16 (D-074):** 17 now names the MISO exception: MISO is compared only in the cycles the host samples it.

### Q30. Replay buffers with `rep_len = 0`

17.2 asks for "capture and replay buffers with `base + len <= 256`". With
`rep_len = 0` the replay length is `cap_w` sampled at START (14.5), and a
replay base other than the capture base can make `rep_base + cap_w` pass
256 although `rep_base + rep_len` does not. **Proposed reading:** `len` is
the length the engine uses, `n_rep` for a replay. Test:
`test_outside_the_constraint_replay_length_0_past_word_255_differs`.


**Settled 2026-12-16 (D-074):** 17.2 now uses n, the entries actually used (the last capture's count for a replay length of 0).

### Q31. Section 13: the model API for the widened host registers

Section 13 lists `host_set_pc(tid, pc)`, `host_cap_buf(word)` and
`host_rep_buf(word)` with "the two-byte registers as little-endian 16-bit
words", and says nothing for byte 2 or for the byte-level rules of 10.3
(byte 0 clears bit 8, byte 1 or 2 sets it). **Chosen in the model:**
`host_set_pc` takes a 9-bit PC; `host_cap_buf` / `host_rep_buf` take the
three data bytes as a little-endian word (bits 23:16 = byte 2), so a 16-bit
word is a write of bytes 0 and 1 and clears both bit 8s, as 10.3 does; new
byte-level methods `host_pc_byte(tid, k, byte)`, `host_cap_buf_byte(k,
byte)`, `host_rep_buf_byte(k, byte)` and read helpers
`cr.cap_buf_byte(k)`, `cr.rep_buf_byte(k)`, `cr.count_byte(k)` follow the
tables of 10.3 and 10.4; `keyersim_n.TileHost` uses them. Proposed for 13:
name these methods. The lockstep harness (`test/keyer_tb.py`) passes
`u_host.cap_buf_val` / `rep_buf_val` to `host_cap_buf` / `host_rep_buf`
and masks `imem_addr` with 0xFF; whoever updates it for the 0.7 RTL has to
pack those values in this layout (or call the byte methods) and use
`& 0x1FF`.


**Settled 2026-12-16 (D-074):** accepted as the model's API; section 13 lists observability names only, and the byte-level methods are the model's own.

### Q32. `fw/i2c_slave.s` is outside 17.1 (D-072: "existing firmware stays valid")

D-072 says the encoding does not change, "so existing firmware stays
valid". `fw/i2c_slave.s` computed its table entry as `MOV r3, r1; SHL r3;
ADDI r3, TABLE` with TABLE = 128, a negative simm8 (-128): r3 = 2 * pointer
- 128 = 0xFF80 + 2 * pointer, and `JMPR r3` reached TABLE + 2 * pointer
only because 0.6.1 takes rs[7:0] ("(mod 256)" in its comment). Under 0.7
(rs[8:0]) it jumps to 0x180 + 2 * pointer: 7 tests of
`tools/test_fw_i2c_slave.py` fail on the 0.7 model (every master read
returned 0xFF). The model follows 12 (`PC <= rs[8:0]`); the firmware is
what breaks 17.1 ("no JMPR from a register with bit 8 set"). **Proposed**
(committed separately so it can be dropped): `LDI r3, TABLE; ADD r3, r1;
ADD r3, r1`, the same three one-slot instructions, so the timing is
unchanged; r3 is below 256 on both versions. Its image changes in words
44 to 46 (0x2C to 0x2E) only; every other `fw/*.s` image is identical. All 36 i2c slave
tests pass on the 0.7 model and on the 0.6.1 one
(`tools/test_lineage.py::test_i2c_slave_transactions_pass_on_the_0_6_1_model_too`
for two of them). No other firmware has a JMPR from a computed register
that can have bit 8 set (`usb_ls_device.s` loads labels with LDI and adds
16; `i2c_master.s` and `i2c_slave.s` return through RDLR), and `can.s`,
the one 256-word image, ends with `RET`.


**Settled 2026-12-16 (D-074):** accepted: the fix to fw/i2c_slave.s (LDI instead of ADDI for the table base) is kept, BUGS 103; D-074 corrects D-072's "existing firmware stays valid".

## 2026-12-16 (RTL, SEMANTICS v0.7 with D-074)

### Q36. CAP_BUF / REP_BUF written byte by byte, against section 17

10.3 now writes CAP_BUF and REP_BUF byte by byte: byte 0 `base <= {0,
byte}`, byte 1 `len <= {0, byte}`, byte 2 the two bit 8s. 0.6.1 wrote base
and length together when byte 1 completed (Q17, "a shorter transaction has
no effect"). The RTL follows 10.3 (one pulse per byte, with its index; the
model does the same, `tools/test_imem512.py::test_spi_cap_buf_and_rep_buf_byte_2`).
Two cases 17 does not exclude then differ from 0.6.1: (a) a one-byte
CAP_BUF or REP_BUF write sets base in 0.7 and does nothing in 0.6.1;
(b) a capture that writes, or a replay that reads, the program memory
between bytes 0 and 1 of a CAP_BUF / REP_BUF write uses the new base in
0.7 and the old one in 0.6.1. **Proposed** for 17.2: "a CAP_BUF or REP_BUF
write carries bytes 0 and 1, and is not made while the capture (CAP_BUF)
or the replay (REP_BUF) is running". `formal/lineage_s1.sh` assumes
exactly this (A6 in `formal/lineage/gen.py`); `keyerhost` and
`test/keyer_tb.py` always send both bytes. The alternative, keeping Q17's
"written together after byte 1" for bytes 0 and 1 in 0.7, contradicts the
10.3 table and the model, so it is not what the RTL does.


**Settled 2026-12-16 (D-077):** the proposal is taken (D-077): 0.7 keeps 10.3's byte-by-byte writes, which reverses Q17's "written together when byte 1 completes" for CAP_BUF and REP_BUF only; 17.2 gains the rule A6 assumes.

### Q37. Section 13: the RTL names for the byte-level host pulses

13 lists `u_host.pc_we .pc_val .cap_buf_we .cap_buf_val .rep_buf_we
.rep_buf_val` with the model calls `host_set_pc(tid, pc)` and
`host_cap_buf(word)` / `host_rep_buf(word)`. In the 0.7 RTL `pc_we` pulses
for PC byte 0 and byte 1, with the new `u_host.pc_hi` (1: byte 1, bit 0 of
`pc_val` is PC[8]); `cap_buf_we` / `rep_buf_we` pulse for each of bytes 0
to 2 with `cap_buf_val` / `rep_buf_val` the byte (8 bits, was {byte 1,
byte 0}) and the new `u_host.buf_idx` its index. The lockstep harness
mirrors them with the model's byte methods (`host_pc_byte`,
`host_cap_buf_byte`, `host_rep_buf_byte`, Q31). **Proposed:** 13 lists
`pc_hi` and `buf_idx` and names the byte methods.


**Settled 2026-12-16 (D-077):** accepted: `u_host.pc_hi` and `u_host.buf_idx` are RTL names for the harness; section 13 lists the model's observability names only.

### Q38. Test images of 512 words

`keyerasm.to_list` now pads to 512 words. A test that loads such an image
from word 0 transfers words 256 to 511 (outside 17.2) and, through the
driver, reads ID's version byte (outside 17.3), so the cocotb comparison
with the 0.6.1 tile (tb.v `LINEAGE`) stops it. The cocotb helpers pass 256
explicitly (`test/test.py` `IMAGE_WORDS`, `test/test_keyer_n.py`); programs
that use words 256 and up are in `test/test_s1.py`. Not a spec change;
noted because a 512-word default is now the normal image for the host
tools.


**Settled 2026-12-16 (D-077):** accepted: test helpers pass the size they mean (256 for images compared with the 0.6.1 tile); `keyerhost`'s ID and 3-byte reads are outside 17.3, so those driver tests run with the 0.6.1 comparison off, as written.

## 2026-12-16 (golden model, SEMANTICS 0.8 section 18, crossbar v2)

### Q33. 18.4's first property and MISO

18.4: "With every `pass[P][7]` = 0 and every `loop[j][7]` = 0, the pads and
every tile's inputs are those of section 16." The pad `uo[0]` (MISO) is not:
with the enables 0 the host may still read PASS and LOOP, which return the
stored bytes (18: "Unused bits are stored and read back as written", so a
byte such as 0x7F is possible with bit 7 clear), where the 0.6.1 front end
returns 0; and MCID's second byte is 2 where 0.6.1 sends 1. 18.5 states its
own constraint correctly (no 0x74/0x75, no MCID second byte).
**Chosen in the model:** the register reads as 18 and 16.2 define them (the
model is not changed by this question). The randomized check of 18.4
(`tools/test_xbar_v2.py::test_18_4_every_enable_zero_equals_section_16`)
compares every pad and tile input with the 0.6.1 model every cycle and
exempts only `uo[0]` during host reads of 0x73 to 0x75, where it does
differ (the test asserts that it did). **Proposed wording:** "..., the pads
other than `uo[0]` during a host read of MCID, PASS or LOOP, and every
tile's inputs, are those of section 16", or restrict the bullet to the
crossbar's outputs and leave the host reads to 18.5. A formal property on
the RTL should state the same exemption, or fail on MISO.


**Settled 2026-12-16 (D-075):** accepted: 18.4's first property now exempts `uo[0]` (MISO) during host reads of 0x73 to 0x75.

### Q34. "A shared pin is never driven high" and the `uo` pins

18.4, third bullet: "a shared pin is never driven high, passed through or
not". For `uio` pins that is 16.3's wired-AND (`uio_out` = 0). A shared
`uo` pin is "the AND over k in O of `uo_k[q]`" (16.3), which is 1 when every
owner drives 1, so a shared `uo` pad is driven high then; 16.3's own
property sentence is about `uio` (it is written with `uio_oe & uio_out`).
**Chosen in the model:** 16.3 as written (the AND), and PASS ignored on a
shared `uo` pin as on a shared `uio` pin (18.2's first bullet covers both).
**Proposed wording:** "a shared `uio` pin is never driven high; a shared
`uo` pin is the AND of its owners' bits, passed through or not".


**Settled 2026-12-16 (D-075):** accepted: "a shared `uio` pin is never driven high" (a shared `uo` pin is the AND of its owners' bits, 16.3).

### Q35. LOOP of a `uo` pin passed through from the same input (noted, no change proposed)

18.3 hands the tiles `uo[q]` of the same cycle "after 16.3 and 18.2", and
18.2 lets `uo[q]` be a pass-through from any input pin, including the
`ui[3 + j]` that `loop[j]` replaces. This is not a combinational loop:
18.1 defines `xs(c)[s] = pad(c - 2)[s]` on the **pad**, not on what LOOP
gives the tiles, so the pass-through reads the outside `ui[3 + j]` through
two flops, and `uo[q]` is a function of registered state only (the tiles'
drive registers, the MISO flops, the IRQ conditions, `own`, `pass`, `xs`).
The tiles then get the outside pad two cycles late and read it four cycles
late. Even if `xs` sampled the looped value there would be two flops in the
path, never a combinational one. **Chosen in the model:** `xs` samples the
pads (uio pad levels and ui pads), as written; checked by
`tools/test_xbar_v2.py::test_loop_of_a_pin_passed_through_from_the_same_input_is_not_a_loop`.
The RTL must take `xs` from `ui_in`/`uio_in`, not from the tiles' looped
`ui` bus, to match. A one-line note in 18.3 would keep an RTL author from
wiring it the other way.


**Settled 2026-12-16 (D-075):** noted: 18.1 synchronises the pad (`ui_in`/`uio_in`), never the looped value; 18.3 now says so.

## 2026-12-16 (RTL, SEMANTICS 0.8 section 18: `src/keyer_front.v`, `src/keyer_xbar.v`)

Written from SEMANTICS 18, 16 and 10.1/10.2; the golden model
(`tools/keyersim_n.py`, `tools/legacy/`) was not opened. The cocotb harness
uses the model's `tile_miso`, `tile_ui(k)`, `fe.pass_` and `fe.loop`, found
by listing the objects' attributes.

### Q39. XOR on a `uio` pin whose owner has it in open-drain mode

18.2 takes `b(c)` from `uio_out_k[p]`. In open-drain mode 5.3 keeps
`uio_out[p]` = 0 (`SET` releases the pin through `uio_oe`), so an owner
that has its pin open-drain can never flip a passed-through bit; only the
push-pull `uio_out` register reaches the XOR. 18.2's sentence "Firmware
flips a chosen bit by setting its output to 1" is true only in push-pull
mode. **Chosen in the RTL:** as written (`uio_out_k[p]`, whatever the
mode), the cheapest: one AND per pin. **Proposed wording** for 18.2: "On a
`uio` pin `b` is the owner's `uio_out_k[p]`, which is 0 in open-drain mode
(5.3): an owner flips bits with the pin in push-pull mode (its `uio_oe_k`
is ignored, so the push-pull pin need not be enabled)."

### Q40. Registers 0x76 and 0x77

18 adds 0x74 and 0x75; 16.2 says nothing of 0x76 to 0x7F except that a
tile treats them as "others" (10.3, 10.4: write ignored, read 0), and the
front end's MISO is "0 otherwise" (16.2). **Chosen in the RTL:** the front
end decodes 0x70 to 0x77 (command bits 6:3 = 1110, one comparator fewer
than 0x70 to 0x75); 0x76 and 0x77 have no bytes, so a write changes
nothing and a read sends 0, which is indistinguishable at the pads from
not decoding them. No spec change needed; noted because the RTL's `hit`
flag is set for them.

### Q41. 18.5: what "takes the second byte of MCID" means at the pins

18.5's constraint says no host read "takes the second byte of MCID". A read
of exactly one byte also ends with the falling SCK edge that loads byte 1
(10.2: a byte is sampled on the first falling edge after the previous
byte's last rising edge), and MISO then carries byte 1's MSB until CS_n
high is acted on (10.1). That MSB is 0 at s0 (version 1) and now (version
2), so the pads agree; they differ only from the seventh bit of byte 1 on.
**Chosen in the lineage proof** (`formal/lineage_props.sv`): no SCK rising
edge after the eighth of data byte 0 in a read of 0x73 (slightly stronger
than the pads need; a one-byte MCID read is allowed). **Proposed wording**
for 18.5: "no host read of MCID clocks a rising SCK edge of its second
byte".

Settled (D-078): Q39 and Q41 take the proposed wording into SEMANTICS 18.2
and 18.5; Q40 needs no change.

## 2026-12-16 (golden model, SEMANTICS 0.10 section 19: per-tile program memory)

### Q42. CAP_CFG's two bytes, on a 256-word tile and on a 512-word one

Section 19 says a 256-word tile's "CAP_BUF and REP_BUF take two bytes,
written together when byte 1 completes", which is Q17's resolution 17 at
0.6.1. Resolution 17 covers CAP_CFG too ("a two-byte register is written
once, when its byte 1 completes; a transaction ending after byte 0 changes
nothing"), and D-077 keeps it for CAP_CFG in 0.7. But the CAP_CFG row of
10.3 says only "bytes 0, 1", at keyer-s0 and now, and section 19 does not
name CAP_CFG.

**Chosen in the model** (`tools/keyersim_s0.py`, `TileHost256`): on a
256-word tile CAP_CFG is written as resolution 17 says, like CAP_BUF and
REP_BUF (bytes 2 and up ignored). This is not a new reading: it is
keyer-s0's tile as resolution 17 and D-077 describe it.

**Not changed, noted:** the 512-word tile's pin-level host model
(`keyersim_n.TileHost`, used only without the RTL; the lockstep mirrors
the RTL's pulses) still writes CAP_CFG byte by byte (its choice, Q26 (c)),
which differs from D-077's "CAP_CFG keeps Q17" for a one-byte CAP_CFG
write and in the cycles between the two bytes. Section 19 says tile 0 is
the current tile, so this session left it as it is. **Proposed wording**
for 10.3's CAP_CFG row: "bytes 0, 1, written together when byte 1
completes (a transaction that ends after byte 0 changes nothing; further
bytes ignored)", and the model's TileHost then follows it (a model change,
for the golden-model session once the wording is taken).

## 2026-12-16 (RTL, SEMANTICS 0.10 section 19: the hybrid's 256-word tiles)

Written from SEMANTICS 19, 16 and 17 and D-083, D-085, D-086; the golden
model was not opened.

### Q47. Where the size switch lives: `keyer_tile` (D-085) or the top

D-085 says `keyer_tile` gains a parameter `MEM_WORDS` and, at 256, builds
`keyer_s0_tile` in a generate branch, with the 512-word body unchanged.
In Verilog-2005 (12.4.2) any conditional generate block is a scope of its
own, so the 512-word body would move from `keyer_tile` into a named (or
`genblkN`) block, and every hierarchical path into a 512-word tile would
gain a level. Those paths are used where this change may not edit them:
`test/tb.v` (`frozen.u_host.reg_sel`, `.byte_idx`, `.is_write`,
`.imem_addr_q` for the lineage check), `test/test.py` and `test/test_s1.py`
(`tile0.u_tile.u_imem.mem`), `test/test_mut_core.py`
(`tile0.u_tile.u_imem.u_sram`), `formal/lineage/gen.py` (probes
`u_imem.p_*`, `u_host.*` by flattened name), `tools/mutate.py` (`c:u_imem`),
and `src/config.json`'s MACROS (`tile0.u_tile.u_imem.u_sram`). A 256-word
tile inside `keyer_tile` would also put its macro at
`tileK.u_tile.<block>.<inst>.u_imem.u_sram`, where
`tools/test_pdn_check.py` already expects `tile1.u_tile.u_imem.u_sram`.

**Chosen in the RTL:** the switch is in the top. `keyer_tile` and its
modules are unchanged, byte for byte. For each tile the top has a case
generate whose two alternatives are both named `tileK` (legal in
Verilog-2005, 12.4.2's example): `keyer_tile u_tile` when `MEM512[k]` is 1,
`keyer_s0_tile u_tile` when it is 0, with the same port connections. (A
nested `if` would be the textbook form, but Yosys 0.71 names the inner
scope `genblkN`; the case form gives `tileK.u_tile` in Icarus, Verilator
and Yosys.) Every SRAM is then `tileK.u_tile.u_imem.u_sram`, 512 x 16 or
256 x 16 by MEM512. The gates are those of D-085 (each tile builds one
datapath; the switch is elaboration only), so neither reading is cheaper.
The proof (`formal/legacy_s0/equiv.sh`) takes as its gate the tile the
hybrid top (NCORES 3, MEM512 1) instantiates for tiles 1 and 2, after
checking that it is `keyer_s0_tile` there and `keyer_tile` for tile 0, so
it proves what D-085's "keyer_tile at MEM_WORDS 256" was to prove.
**Proposed wording** for D-085 (a new entry, since DECISIONS is
append-only): "The top gains `MEM512`; tile k is `keyer_tile` (512 words)
or `keyer_s0_tile` (256 words) as bit k says, both at `tileK.u_tile`.
`keyer_tile` is unchanged." SEMANTICS 19 needs no change.

## 2026-12-16 (golden model, SEMANTICS 0.11 section 15.8: serializer mode 3)

Written from SEMANTICS 15 (15.1 to 15.8), 5.2, 5.3 and DECISIONS D-087;
`src/` and `formal/` were not opened. Model: `tools/keyersim.py`
(`_ser_spi_tx`, `_ser_spi_miso`); tests: `tools/test_ser_spi.py`.

### Q43. Section 17's lineage constraint does not exclude mode 3

17 says a 0.7 tile is cycle-identical to keyer-s0's tile under constraints
1 to 4. From 0.11 a `SERCFG` with `cfg[1:0] = 3` makes the 512-word tile an
SPI master (15.8) while keyer-s0's tile treats mode 3 as off, so a program
inside 1 to 4 that selects mode 3 drives SCK on one and nothing on the
other (`test_outside_the_constraint_mode_3_differs` in
`tools/test_lineage.py`). **Chosen in the tests:** `fw/spi_ser_master.s`
(the only firmware using mode 3) is left out of
`test_firmware_runs_identically_on_0_6_1_and_0_7` by name (`MODE3_FW`); the
model is unaffected. **Proposed wording**, a fifth constraint in 17: "5.
**No `SERCFG` selects mode 3** (`rs[1:0] = 3`): 0.11 made it the SPI master
of 15.8, which 0.6.1 treats as off." The 0.7-to-0.6.1 equivalence proof in
`formal/` (if it covers the serializer) needs the same assumption. Section
19's 256-word tile is keyer-s0's and has no mode 3, so 19 needs no change.

### Q44. `rx_pipe`: the tick's `<= 2` and the every-cycle decrement in one cycle

15.8 writes `rx_pipe <= 2` in a symbol tick with `rx_pend(c) = 1`, and
`rx_pipe <= rx_pipe - 1` in every cycle with `rx_pipe(c) != 0`, without
saying which wins when both apply. At T = 1 they meet at every bit: the
tick that hands bit i + 1's `rx_pend` to the pipe is the cycle in which bit
i's capture (`rx_pipe(c) = 1`) is taken. (At T >= 2 they never meet.)
**Chosen in the model:** in that cycle the capture is taken (it reads
`rx_pipe(c) = 1`) and `rx_pipe <= 2` stands. It is the only reading under
which 15.8's "every bit sent gives exactly one capture" holds at T = 1 (the
other loses every second bit), and in hardware it is a priority mux
(`tick & rx_pend ? 2 : rx_pipe - (rx_pipe != 0)`). `test_ser_spi.py`
checks it at T = 1 in all four modes (every capture time and every
received byte). **Proposed wording** after "In every cycle in which
`rx_pipe(c) != 0`: `rx_pipe <= rx_pipe - 1`": "(a tick's `rx_pipe <= 2` of
the same cycle takes precedence; the capture of `rx_pipe(c) = 1` is still
taken)".

### Q45. Section 13 does not list `rx_pend` and `rx_pipe`

13's `u_ser` row names the state of 15.1 only; 15.8's two new registers are
missing, so the lockstep harness would not compare them. **Chosen in the
model:** `ser.rx_pend` and `ser.rx_pipe` exist (reset by `rst_n` and
`SERCFG`), but `Serializer.FIELDS`, the model's copy of 13's row, is
unchanged; the two are in `Serializer.FIELDS_3S`. `tools/test_lineage.py`
compares `FIELDS` with the 0.6.1 model, which has no such registers.
**Proposed:** add `.rx_pend .rx_pipe` to 13's `u_ser` row (the RTL keeps
those names) and `SER_STATE` in `test/keyer_tb.py`.

### Q46. Editorial points in 15 after 15.8 (no behaviour question)

- 15.2's `SERCFG` row says "(m is 1 or 2 there: the transmitter leaves IDLE
  only at a symbol tick ...)"; from 0.11 m is 1, 2 or 3, and 15.1's
  `idle(m, p, n)` lists m = 1 and 2 only (15.8 defines `idle(3, p, n)`).
  The model writes `idle(3)` = `write(P, cpol, 1)` with `cpol` of `cfg(c)`.
- Read literally, rule 3's "otherwise `tx_state <= TAIL`" leaves `tx_n` at
  7, through rule 4 and in IDLE until the next start sets it to 0; rule 1
  writes neither `tx_c` nor `tx_app`. The model does exactly that; the RTL
  must too, as the lockstep compares `tx_n`, `tx_c` and `tx_app`.
- 15.8's status paragraph lists bits 3, 4, 5, 6, 8 and 9 as 0 in mode 3;
  bit 10 (`rx_drop`) is 0 as well (only a frame start of 15.5 sets it, and
  `SERCFG` clears it).
- "about 2 T - 1 cycles" from the shift edge on the pad to the sample: in
  the model, a slave that changes MISO d cycles after it sees its shift
  edge on the pad is read right for d <= 2 T - 1 and one bit late for
  d = 2 T (`test_slave_delay_limit`: T = 1, 2 and 5), consistent with
  "T >= 2 leaves at least three cycles".

**Q43 to Q46 resolved (2026-12-16, D-087's author):** all four proposals
adopted in SEMANTICS 0.11. Q43: constraint 5 in section 17. Q44: the
precedence in 15.8's MISO paragraph. Q45: `rx_pend` and `rx_pipe` in 13's
`u_ser` row. Q46: 15.2's "m is 1, 2 or 3", the "no rule writes a register
it does not name" paragraph after 15.8's rule 4, and bit 10 among the bits
that stay 0. The 0.7-to-0.6.1 lineage proof (`formal/lineage/`) gains
constraint 5 as an assumption with the RTL of 3s.

## 2026-12-18 (golden model, SEMANTICS 0.12 section 15.9: stage 3b)

Written from SEMANTICS 15.9 with 14, 15.1 to 15.8 and 19, and DECISIONS
D-092; `src/` and `formal/` were not opened. Model: `tools/keyersim.py`
(`_cap7_takes`, `_cap7_byte`, `_ser_runs_out`, the group-7 branch of
`_cr_cycle`, `_ser_cycle`); tests: `tools/test_iss_s3b.py`.

### Q48. A committing `SERCFG` and 15.9 (c)'s three serializer events

15.2 says a committing `SERCFG` "overrides every engine update of 15.3 to
15.6 in that cycle". 15.9 (c) hangs three things outside the serializer
on the serializer's rules: a **byte completes** ("the receiver's rule
takes a whole byte", 15.5 or 15.8) and a group-7 capture takes it; `end()`
from DATA disarms the capture; the transmitter's data **runs out** ("15.3
rule 4 with `tx_n = 7` and `tx_full = 0`, or 15.8 rule 3 ...") and a
group-7 replay underruns. The text does not say whether a same-cycle
`SERCFG` suppresses these three, as it suppresses the serializer's own
register and pin updates. (15.9 does exclude `SERCFG` from the replay's
apply, explicitly.)

**Chosen in the model:** it does not. The rules still apply in that cycle
(the receiver's state during c is in DATA with `rx_n = 7`, and so on);
only their writes to serializer registers and pins are overridden, as
15.2 says, while the capture's entry, `cap_trig`, `cap_n`, the queue, the
disarm, and `rep_under`/`rep_active`/`rep_done` are capture and replay
state (section 14), which 15.2 does not mention. In hardware this is the
version without a gate: the byte-done, frame-end and run-out strobes are
decoded from the serializer's state and the tick, and need no
`sercfg_commit` term. The model evaluates the engine's rules on a scratch
copy in a `SERCFG` cycle for this. `test_q48_*` in
`tools/test_iss_s3b.py` pin this reading: the byte is taken (the receiver
restarts in HUNT, so the rest of the frame is lost), the capture disarms
(and `rx_end`/`rx_cok` stay 0, from `SERCFG`), the replay underruns.
**Proposed wording**, at the end of 15.9 (c)'s "Order within a cycle":
"A `SERCFG` committing in c overrides the serializer's own updates of c
(15.2) but not these events: a byte that completes in c is taken by the
capture, an `end()` from DATA in c disarms it, and a run-out in c is an
underrun." (If the other reading is preferred, the three tests flip and
the model drops the scratch evaluation.)

Two consequences of the text as written, recorded so the RTL does the
same (no change proposed):

- An underrun and a STOP landing in the same cycle: only START is
  excluded, so `rep_under <= 1` (with `rep_active <= 0`, `rep_done <= 1`
  from both). `test_underrun_and_a_host_start_or_stop_in_the_same_cycle`.
  The exclusion of START changes nothing visible: START itself writes
  `rep_under <= 0`, `rep_active`, `rep_done`.
- With no apply in a cycle where START or STOP lands, 14.6's "not
  counting an entry applied in cycle c" does not apply either: the head
  still counts towards the two-entry limit, so the fetch of that cycle can
  be suppressed (it is, in the model, when the prefetch was full).
  `test_no_apply_when_a_host_start_or_stop_lands[8]` checks `rep_f`.

**Section 8's new sentence** (the stale head before the first push) needs
no model change: `keyersim_n.TileHost` returns 0 for a read of an empty
outbox that was never popped (`last_pop` is reset with the host
interface), one of the values "unspecified" allows; the `Machine` API's
`host_outbox_pop` returns `None` for an empty outbox and has no stale head.

## 2026-12-21 (golden model, SEMANTICS 0.12.1, D-096)

### Q49. Section 19's "as they read at that tag" and the IRQEN exception

10.3 (0.12.1) says IRQEN is registered at the end of e + 3 and that "both
tile kinds do this (section 19)". Section 19's bullet for the 256-word
tile says "Sections 1 to 15 apply as they read at that tag", and at
`keyer-s0` 10.2 put every write, IRQEN included, at the end of e + 4
(`git show keyer-s0:docs/SEMANTICS.md`, lines 393-394, 413). The same
bullet also says the tile's outputs equal keyer-s0's tile's "at every
pin, in every cycle", which D-096 says the RTL does with e + 3. The two
sentences of 19 now point different ways at `uo[1]`, one cycle after an
IRQEN write.

**Chosen in the model:** e + 3 for both kinds (10.3 and D-096 are explicit
and later; the hardware is one register enable, already built that way).
`keyersim_n.IrqenAtByteEnd` is a base of both `keyersim_n.TileHost` and
`keyersim_s0.TileHost256`; the 0.6.1 fixtures in `tools/legacy/` stay
byte copies, and `tools/test_xbar_v2.py` puts the same mixin in front of
its fixture's `TileHost` when it uses that chip as the reference of 18.4
and 18.5. **Proposed wording**, in 19's 256-word bullet list: "- IRQEN is
registered at the end of e + 3 (10.3, D-096), as keyer-s0's tile always
did; keyer-s0's 10.2 said e + 4."

`tools/test_lineage.py` and `test_a_256_word_tile_is_keyer_s0_s_tile` in
`tools/test_keyersim_hybrid.py` still compare against the unpatched
fixtures; neither sends an IRQEN write today, so they pass, but a future
IRQEN write in their sequences would show the fixture's old e + 4 as a
one-cycle difference at `uo[1]`, not a model bug.

## 2026-12-21 (golden model, SEMANTICS 0.12.2, D-097)

### Q50. IMEM_DATA reads: which address the read at a high byte's e + 4 uses

10.4 (0.12.2): "each word is read from memory once, at e + 4 of the
command byte or of the previous word's high byte, and both its bytes come
from that read", and "the address advances by one per word read". The
text does not say when the address register advances, so it leaves open
(a) whether the read at e + 4 of a high byte is of the address before or
after the advance, and (b) whether the read made at the last high byte
(a word that is never shifted out) also advances the address, which a
later IMEM_ADDR read would show.

**Chosen in the model** (`keyersim_n.TileReads`, both tile kinds): the
address advances at the end of e + 4 of each high byte, as the model did
before 0.12.2; the read in that same cycle is of address + 1, the word the
next two bytes return; the read at the command byte is of the address. So
a read of n words leaves the address at start + n, and the extra word read
at the last high byte does not move it. In hardware this is the read port
addressed by `address + 1` when the high byte's strobe is up, `address`
otherwise; the alternative (the read itself increments the address) would
leave start + n + 1. `test_s4_imem_data_word_read_once` checks start + 2
after two words. **Proposed wording**, in 10.4's IMEM_DATA row: "the
address advances at the end of e + 4 of each high byte, and the word read
in that cycle is the one at the advanced address".

Related, and taken from 10.5 as written: the host "generates" a memory
request "only while both threads are stopped", so the model's read takes
the port (making the next fetch invalid, 2.1) only when both threads are
stopped during that cycle. Before 0.12.2 the model took the port at every
low byte's sample, running threads or not. A read while a thread runs
returns unspecified bytes (D-038), so only the fetch is observable.

**Settled** by SEMANTICS 0.12.3 (D-098): the address advances at the end of
each high byte's e + 3, and only if both threads are stopped during that
cycle; the read at e + 4 is of the address as it then stands. The model
follows it (`keyersim_n.TileReads`, both tile kinds): same bytes and final
address as the choice above with the threads stopped; with a thread
running during a high byte's e + 3 the address no longer advances and no
read is made (the choice above advanced it at every high byte). The
command byte's read likewise needs both threads stopped at its e + 3.
Tests: `test_q50_imem_data_read_while_a_thread_runs`,
`test_q50_imem_data_advance_needs_threads_stopped_at_e_plus_3` (512 and
256 words; both fail on bca1184's model).

## 2026-12-21 (golden model, SEMANTICS 0.12.3, D-098)

### Q51. IMEM_DATA writes: the cycle "when the pair completed"

10.3's IMEM_DATA row writes a pair "if both threads were stopped when the
pair completed", and 10.2 says "The byte is complete in cycle e + 3". The
model (both tile kinds, spec-questions Q26 (a)) tested the threads during
e + 4, the cycle the write is asserted. 0.12.3 now states the read side
explicitly at e + 3 ("if both threads are stopped during that cycle",
D-098, taken from the RTL's `imem_allowed`), but the write row was not
touched, so the write condition is left to 10.2's definition. The two
readings differ only when a thread stops at the end of e + 3 of a high
byte (its HALT, or the other thread's STOP): e + 3 drops the pair, e + 4
writes it.

**Chosen in the model** (reading closest to the text, 10.2's "complete in
cycle e + 3"): the threads' state during e + 3 of the high byte;
the write is still asserted during e + 4, with the port, and registered
at its end (`keyersim_n.ImemWriteAtE3`, a base of `TileHost` and
`TileHost256`). Test:
`test_q51_imem_data_write_needs_threads_stopped_when_the_pair_completes`
(512 and 256 words; the boundary case fails on f574de7's model). Not
compared with the RTL (the lockstep harness does not use `TileHost`).
**Proposed wording**, 10.3's IMEM_DATA row: "if both threads were stopped
during the cycle the pair completed (e + 3 of the high byte, 10.2)".
Whether the RTL does this is for a session that may read `src/`.
