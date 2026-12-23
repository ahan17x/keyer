### 3c. Hardware-timed bit flip for pass-through

| Build of the sketch (N bits / M bits / delay bits) | unit alone: cells, flops, um^2 | added to front end + crossbar: cells, flops, um^2 | share of the 1,208,170 um^2 core |
|---|---|---|---|
| 8 / 8 / none, one shot (counts in the registers the host writes) | 155, 27, 2,641 | +201, +27, **+3,125** | 0.26% |
| 16 / 16 / none, one shot | 266, 43, 4,322 | +282, +43, **+4,569** | 0.38% |
| 8 / 8 / none, N and M kept (re-arm, REPEAT) | 258, 43, 4,135 | +285, +43, **+4,413** | 0.37% |
| 16 / 8 / none, kept | 351, 59, 5,637 | not run | (0.47%, unit alone) |
| 16 / 16 / none, kept | 442, 75, 7,045 | +455, +75, **+7,302** | 0.60% |
| 16 / 16 / 16, kept | 547, 91, 8,607 | +561, +91, **+8,784** | 0.73% |

The frozen front end and crossbar without tiles (NCORES = 3) are 1,603 cells,
268 flops, 26,833 um^2 by the same recipe; the third column is the difference
against that with the scratch copies, so it includes the two register
decodes, the read-back and the 14 AND/XOR pairs on the pads.

| Timing (ABC on the mapped netlist, no wires) | typ | slow |
|---|---|---|
| unit alone, worst path (a 16-bit decrement and compare) | 1.3 ns | 2.1 ns |
| front end + crossbar, worst path: frozen -> with the unit (16/16 kept) | 1.87 -> 2.89 ns | 2.83 -> 4.43 ns |
| logic ending at the pads (clock to `uo`/`uio`): frozen -> with the unit | 0.62 -> 0.60 ns | 0.98 -> 0.94 ns |
| for scale: the frozen tile's worst path, same method (3a) | 5.66 ns | 8.80 ns |

The unit is nowhere near the chip's critical path, and it adds no cell depth
to a passed-through pad (6 cells before and after; the difference is ABC
noise). `hf` comes from two state flops.

**Reproduce.**

```sh
export LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib
python3 review/p3/c_bitflip/mk_rtl.py          # scratch keyer_xbar.v, keyer_front.v from keyer-s5 by exact replacement
bash review/p3/c_bitflip/run_tb.sh             # self-checking bench, four builds: 8,675 cycle checks, 0 mismatches
bash review/p3/c_bitflip/run_area.sh /tmp/p3c  # every area and timing figure above
(cd review/p3/c_bitflip/rtl && verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL \
    keyer_flip.v keyer_xbar.v keyer_front.v p3_fx_flip.v --top-module p3_fx_flip)   # clean, also with -GFLIP_DB=2, -GFLIP_SHADOW=0
```

Outputs as run on 2026-12-23: `run_tb.out`, `run_area.out`.

#### What firmware can do today (from SEMANTICS and `fw/` on origin/fw)

- **Pass-through** (18.1, 18.2): pad -> two flops (`xs`) -> 16:1 mux -> XOR
  with the owning tile's output bit -> pad. Exactly two cycles (33.3 ns at
  60 MHz) behind the source, sampled on the 60 MHz clock.
- **A flip** is a tile driving its output bit to 1 for the cycles to invert
  (`fw/bitflip.s`, 28 words; `fw/fault_at.s`, 39 words; `fw/i2c_meddle.s`,
  22 words, pulls a shared line low instead).
- **Reaction time.** A pad change in cycle e reaches `level` in e + 2 and is
  seen by `WTF`/`WTR` at the thread's one slot in e + 2 or e + 3 (7.2). The
  next instruction runs two cycles later and its pin write shows on the pad
  the cycle after (isa.md 1). So the earliest flip starts in e + 5 or
  e + 6: 3 or 4 cycles after the edge appears on the passed copy, and which
  of the two is decided by the edge's phase against the slots.
- **Placement and width.** A thread acts only in its slots, every second
  cycle, whether or not the tile's other thread runs (2.1), and every tile
  has the same slot parity (16). Start and width are therefore on a
  2-cycle grid: `fault_at.s` lands "within one cycle of the cycle asked
  for"; `bitflip.s` at 115,200 baud (521 cycles a bit) flips 520 to 522
  cycles, each end within 2 cycles of the bit edge. The narrowest flip is 2
  cycles (`SET` then `CLR`).
- **Counting edges** costs two slots an edge (`wtf SCL` / `djnz`,
  `i2c_meddle.s`), so same-polarity edges must be at least 4 cycles apart:
  15 MHz at best, with the thread doing nothing else.
- **Fastest line on which one bit can be flipped:** docs/faults.md rule 4
  sets it at a unit interval of 8 cycles (7.5 Mbit/s at 60 MHz), "tile 1's
  actions land on every second cycle, and the pass-through adds two". Two
  rows of the fault matrix are "too fast" for it: AUD (4 cycles) and
  10BASE-T transmit (3 cycles a half bit).
- It also costs a tile: the fault matrix gives tile 1 to `fault_at.s`.

#### Spec note

One unit in the crossbar. No new opcode, no tile change: it is two more
front-end registers, written with the timing of OWN and PASS (a byte takes
effect at the end of e + 4). 0x76 and 0x77 already decode as front-end
registers that tiles ignore (`keyer_front.v`'s header), so they are free.

| Reg | Name | Write | Read |
|---|---|---|---|
| 0x76 | FLIPN | bytes of N, then M, then D, least significant byte first | 0 |
| 0x77 | FLIPC | byte 0: bit 7 ARM, bit 6 REPEAT, bit 5 FALL, bit 4 RISE, bits 3:0 SRC (input pin 0-15) | bit 7 busy, bits 6:0 as written |

- **Which pins flip.** Bit 5 of a pin's PASS byte (stored today, unused):
  a passed-through pin with it set shows `xs[src] XOR b XOR hf`. Any number
  of the 14 pins can opt in, so both lines of a differential pair flip in
  the same cycle and a clean copy beside them does not.
- **Timing.** `x(c) = xs(c)[SRC]`, which is what a pass-through of SRC shows
  on its pad during cycle c. An edge is seen in cycle c when `x(c) !=
  x(c - 1)` with the chosen polarity. If the Nth counted edge is seen in
  cycle c, `hf` is 1 during cycles c + 1 + D to c + D + M and 0 otherwise.
  So with D = 0 the copy is inverted from the second cycle of the level
  that edge brought, for exactly M cycles; resolution one cycle, no
  software in the path. N and M are 1 to 2^width (0 means 2^width); D is 0
  to 2^width - 1.
- **Arming.** A FLIPC write with ARM = 1, landing at the end of cycle w,
  counts edges from w + 2 (w + 1 is skipped: the edge detector still holds
  the old SRC's level; the bench found this) and restarts a busy unit. ARM
  = 0 stops it, `hf` 0 from w + 1. After the flip: REPEAT = 1 counts N edges
  again from the next cycle (a fault every N edges); REPEAT = 0 goes idle
  and busy reads 0. Reset: idle, all 0, so the crossbar is today's.
- **One-shot build.** Without the kept copies of N and M the counters are
  the registers the host writes: FLIPN must be rewritten before each ARM,
  and there is no REPEAT and no delay.
- **LOOP and capture.** The unit reads `xs`, the pads only, never a looped
  value (as 18.3 says of the crossbar's synchroniser). A tile that loops a
  flipped `uo` pin back, or captures a flipped `uio` pad, sees the flip as
  it sees any pad level: two cycles later. Nothing in a tile changes.
- **Limits.** The count is on synchronised edges, so a level shorter than
  one cycle can be missed; the bench counts a 30 MHz square wave only
  because its edges are aligned to the clock. A flip cannot start in the
  same cycle as its trigger edge (that needs a third data flop or a
  combinational detect on the output path). The trigger is an edge count:
  "bit 5 of the third UART frame" still needs firmware, or D measured from
  the first start bit. Only the host can arm it, not a tile. The
  pass-through's own one-cycle sampling uncertainty is unchanged.
- **Lineage.** As 18.5: equal to keyer-s5 while the host never addresses
  0x76 or 0x77 (and the MCID version byte, 3). PASS bit 5 alone changes
  nothing, because `hf` is 0 until FLIPC is written.

#### RTL sketch and bench

`rtl/keyer_flip.v` (the unit, about 100 lines of logic; parameters NB, MB, DB,
SHADOW), `rtl/keyer_xbar.v` and `rtl/keyer_front.v` (keyer-s5's files with
the edits of `mk_rtl.py`: five ports, one instance, `^ (pb[5] & hf)` on
two lines; two register decodes and one read-back), `rtl/p3_fx_frozen.v`
and `rtl/p3_fx_flip.v` (front end + crossbar without tiles, for the area
comparison). Verilog-2005, `default_nettype none`, synchronous active-low
reset, clean under the project's Verilator flags.

`tb_flip.v` drives the scratch crossbar with random pads and compares five
passed pads and `hf` in every cycle with a reference written from the
timing rule in absolute cycle numbers. From `run_tb.out` (16/16 build):

| Case | Result on the pads |
|---|---|
| 3rd rising edge, M = 5 | flipped copy differs from the clean copy in 5 cycles, c + 1 to c + 5 |
| 1st falling edge, M = 1 | 1 cycle, c + 1 |
| 10th edge of a 15 MHz line, M = 2 | 2 cycles, c + 1 to c + 2 |
| 7th rising edge of a 30 MHz clock-aligned line, M = 3 | 3 cycles, c + 1 to c + 3 |
| D = 7, M = 4 (delay build) | 4 cycles, c + 8 to c + 11 |
| D = 300, M = 4 | 4 cycles, c + 301 to c + 304 |
| trigger on pin 14, 40th edge, M = 100 | 100 cycles, c + 1 to c + 100 |
| ARM = 0 during a 200-cycle flip | the copies are equal from the next cycle |

#### Cost to verify

Stage 2 (crossbar v2, the same two modules, 2026-12-16) is the measure: it
took `formal/xbar.sby` (233 lines of properties), `enoff.sby`,
`lineage.sby`, `test/test_xbar2.py` (482 lines), 15 firmware tests on the
three-tile model and a mutation run, in about one session. For this unit:
1. SEMANTICS 18.6 with the table above; a DECISIONS entry (the ISA is
   untouched; the front-end version becomes 3).
2. Golden model: the unit in the three-tile model (about 40 lines), written
   from the spec by the model side.
3. Formal: `hf` is 1 in exactly the M cycles the rule names (a reference
   counter in the property file); a passed pad equals `xs[src] ^ b ^
   (pass[5] & hf)`; with FLIPC never written the pads equal keyer-s5's
   (extends `enoff.sby` and `lineage.sby`). The state is 43 to 91 flops of
   counters, so induction needs the usual counter invariants.
4. cocotb lockstep through the pads (extend `test_xbar2.py`), and one row
   of the fault matrix redone with the unit instead of tile 1.
5. Mutation on `keyer_flip.v`, `keyer_front.v`, `keyer_xbar.v` (those two
   and `keyer_tile.v` are 367 mutants today) with 0 survivors.
6. One layout run under the merge rule. The tiles' lineage proofs are not
   touched.

About two sessions of work and three long CI runs (check, mutation, gds).

**Caveat.** It does not replace firmware flips: it removes the 2-cycle grid,
the 3-to-4-cycle reaction and the tile, for flips that an edge count and a
delay can name. Whether any protocol in the catalogue needs that is part
2's question; the two "too fast" rows of the fault matrix are the only
evidence in the repo.
