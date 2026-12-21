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
