### 3a. The CRC unit (branch s3a) with `chain` restructured

| | cells | flops | area, um^2 | share of the 1,208,170 um^2 core |
|---|---|---|---|---|
| `keyer_crc` alone, origin/s3a | 835 | 64 | 10,983 | 0.91% |
| `keyer_crc` alone, restructured (`review/p3/a_crc/rtl/keyer_crc.v`) | 835 | 64 | 10,983 | 0.91% |
| tile 0 (`keyer_tile`, SRAM black-boxed) at keyer-s5 | 9,847 | 1,621 | 162,287 | |
| tile 0 at keyer-s5 + s3a's `src/` diff + the restructured unit | 10,667 | 1,685 | 173,620 | |
| **delta on the frozen tile** | **+820** | **+64** | **+11,333** | **+0.94%** |
| tile 0 at the merge base (keyer-s4) / at origin/s3a (for comparison) | 9,777 / 10,704 | 1,621 / 1,685 | 161,713 / 174,055 (+12,342) | +1.02% |

Yosys 0.71, `synth/run_sram.ys`'s commands, typ liberty; tiles 1 and 2 are
keyer-s0's and get no unit (D-091 1). s3a's own figure was +11,428 um^2
(WORKLOG 2026-12-18); SIZING 2 had estimated 7,000. In layout, s3a's one
evidence run reached 76.7% against the frozen design's 75.9%.

| Timing | typ | slow | what it is |
|---|---|---|---|
| frozen tile, worst combinational path (ABC, no wires) | 5.66 ns | 8.80 ns | `ir` (SRAM data out) -> decode -> ... -> a flop, 25 cells |
| tile with the unit, worst path (ABC, no wires) | 6.91 ns | 10.72 ns | `ir` -> `rs` select -> register read -> eight CRC steps -> `crc_r`, 23 cells |
| the unit's own chain, `crc_r[0]` -> `crc_r` | 5.10 ns | 7.85 ns | 17 cells; each step's feedback bit drives 32 AND gates |
| frozen layout, run 51012864700 (reg to reg) | +7.62 ns | **+2.08 ns** | slack at 16.667 ns; worst path SRAM `A_DOUT[11]` -> flop |
| s3a's layout, run 51012175389 (reg to reg) | +7.13 ns | **+1.24 ns** | 104.82 / 64.84 MHz possible; the job log, not the reports |

So `CRCB` is on the core's longest kind of path (memory read, decode,
register read, then the operation) and becomes the tile's worst path before
layout: +1.25 ns typ, +1.92 ns slow in ABC's estimate. The real layout of
s3a closed timing but gave up 0.83 ns of the 2.08 ns slow-corner slack. In
the frozen layout the SRAM's data arrives 8.09 ns after the clock edge at
the slow corner (1.43 ns clock + 6.66 ns clock-to-out) and the logic after
it takes 7.32 ns of the 9.40 ns available (required time 17.48 ns); the CRC
path has to fit in the same 9.40 ns. Not
verified: that the s3a run's worst path is the CRC path (its reports were
not downloaded; only the job log was read).

**Reproduce.**

```sh
export LIB=.../sg13cmos5l_stdcell_typ_1p20V_25C.lib RUN=.../run51012864700/GDS_logs/runs/wokwi
bash review/p3/a_crc/mk_trees.sh /tmp/p3a      # scratch trees from git objects; prints the apply and conflict lists
bash review/p3/a_crc/lint.sh                   # the project's Verilator lint on s3a and on s3a + the restructured unit
bash review/p3/a_crc/equiv.sh                  # restructured unit against origin/s3a's: proven 64 of 64
bash review/p3/a_crc/run_area.sh /tmp/p3a      # every area and ABC timing figure above (36 yosys runs, 10 to 15 minutes)
bash review/p3/a_crc/evidence_gds.sh           # s3a's layout run from its job log (gh, read-only), the frozen run from $RUN
sed -n 1,190p $RUN/58-openroad-stapostpnr/nom_slow_1p08V_125C/max.rpt   # the frozen worst path
```

Outputs as run on 2026-12-23: `lint.out`, `equiv.out`, `mk_trees.out`,
`run_area.out`, `evidence_gds.out` in this directory.

#### What the unit is (SEMANTICS 0.13 section 15.10 on origin/s3a, D-093)

One unit in tile 0 only (the 512-word tile; D-091 1), shared by its two
threads, for CRCs the firmware computes over bytes it already holds. It is
separate from the serializer's fixed CRC-16/CRC-32 registers. State:
`crc_r` (the register) and `crc_p` (the polynomial), 32 bits each, cleared
by `rst_n` only. One step is the reflected form: `fb = r[0] ^ b`,
`r' = r >> 1`, `r' ^= crc_p` if `fb`. Eight instructions, taken from the
serializer's unused function codes 6 to 13, each one slot, none blocking:
`CRCB rs` (eight steps, `rs[0]` first), `CRC1 rs` (one step), `CRCWL/CRCWH
rs` and `CRCPL/CRCPH rs` (write the halves of `crc_r` and `crc_p`),
`CRCRL/CRCRH rd` (read a half and set Z, so a residue check is a read and a
branch). Any width up to 32 works right-aligned; there is no width, final
XOR or reflect register. Most-significant-bit-first CRCs (SD, CAN, FlexRay)
run mirrored: `REV8` before `CRCB` and one reflection at the end. ISA
version 5. s3a's one firmware port (`fw/usb_power_delivery_crc.s`) went
from 254 to 247 words (commit 87d1ba2's message).

#### The UNOPTFLAT failure and the fix

- **What failed.** check 51012175450, step "Verilator lint", default and
  hybrid builds, with Verilator **5.020** (Ubuntu 24.04's package):
  `%Warning-UNOPTFLAT: src/keyer_crc.v:37:21: Signal unoptimizable: Circular
  combinational logic: '...u_crc.chain'`. Every other step of that check
  passed, including the unit's own proof (`formal: CRC unit`, PASS), the
  three cocotb suites (111 tests each, 0 failed) and 2,112 Python tests
  (`gh run view 51012175450 --log-failed`).
- **Not reproducible as-is on this Mac.** Homebrew's Verilator is 5.052,
  which rewrites the logic before it orders it and reports nothing on the
  s3a tree with the project's command. That is also why a local
  `check_all.sh` passed before the push. With `-O0` added (its rewriting
  off) 5.052 reports the same loop through `chain` on s3a (`lint.out`); the
  frozen tree is clean with `-O0`. I could not run 5.020 here.
- **Cause.** `chain` is one 288-bit signal. Each generate stage reads
  bits `32i +: 32` and assigns bits `32(i+1) +: 32`. Verilator orders
  combinational logic per signal, so it sees `chain` depending on `chain`.
  There is no real loop: each bit depends only on lower stages.
- **Fix.** The step is a function `cstep(r, p, b)`, as 15.10 writes it, and
  each stage's result is its own wire: `s1 = cstep(crc_r, crc_p, wdata[0])`
  to `s8 = cstep(s7, crc_p, wdata[7])`. No signal is read and written by the
  step logic, so the order is a line. No lint pragma. Ports and state are
  unchanged.
- **Checked.** The project's lint command is clean on s3a with the new
  file, default and hybrid, with and without `-O0`; the same on keyer-s5
  with s3a's diff applied; Icarus compiles both builds. Yosys proves the new
  module equal to origin/s3a's at every flop input and output bit (64 of
  64, `equiv_make`, `equiv_simple`, `equiv_induct`, as
  `formal/equiv_core.sh` does); a copy with two data bits swapped fails 32
  of 64. Same cell count and area. **Not checked: Verilator 5.020 itself.**
  The first push would show it; the argument that it passes is that 5.020's
  complaint was one signal feeding itself and there is none now.

#### Rebasing on the freeze

keyer-s5 is 66 commits past the merge base (keyer-s4); origin/s3a is 17.
- **`src/` applies cleanly**: `git apply` of s3a's diff to `keyer_core.v`,
  `keyer_tile.v`, `keyer_isa.vh` and the new file succeeds on keyer-s5 with
  line offsets only (the freeze side changed 17 lines of `keyer_core.v` for
  H3, elsewhere in the file).
- **A full merge conflicts in eight files, none in `src/`**: `.gitignore`,
  `docs/SEMANTICS.md`, `docs/spec-questions.md`, `formal/README.md`,
  `formal/legacy_s0/equiv.sh`, `formal/lineage/gen.py`,
  `formal/lineage_s1.sh`, `test/Makefile` (`git merge-tree --write-tree
  --name-only keyer-s5 origin/s3a`).
- **Two real collisions behind those conflicts**: H3 took "section 17
  constraint 8" and lineage assumption "A10" (D-100) that s3a also used, so
  the CRC's become constraint 9 and A11, and SEMANTICS 0.13 becomes a
  version after 0.14.1. `tools/mutate.py` changed by 220 lines on the
  freeze side and must list `keyer_crc.v` again.

#### Cost to verify

Already on s3a (commits 8ab10bd, a2b7bc6, 68295e2, fb14967; all green in
check 51012175450 except lint):
- formal `crc.sby`: the unit against 15.10 with free inputs, `CRCB` against
  a byte-at-once reference; lineage assumption that no CRC instruction runs;
- golden model with 53 ISS tests and known answers (CRC-8, CRC-16/ARC,
  CRC-32, CRC7, XMODEM);
- cocotb: directed tests through the pads, six seeds of random CRC programs
  in lockstep, the USB PD port in lockstep;
- one layout run (51012175389): gds, precheck and gl_test green.

Still to do, in order:
1. Rebase and resolve the eight conflicts, renumber the constraint and the
   assumption (half a day; the lineage proof must be rerun, about 6 minutes).
2. One push: `check` (about 3.5 hours on a runner) must be green on 5.020.
3. A mutation run on `keyer_crc.v`, `keyer_core.v`, `keyer_tile.v` with 0
   survivors after review. None was ever run on the unit. The cores' last
   run (51012965098) was 1,300 mutants in shards of up to 300 minutes.
4. A new layout run on the rebased commit (about 4 hours; s3a's took
   4 h 02 min), then precheck, gl_test, magic, pdn_check. The old evidence
   run does not count: it has no H3 fix.

#### Cheaper variants of the datapath (unit alone, same recipe)

| steps `CRCB` does in a slot | cells | area, um^2 | own chain, typ / slow |
|---|---|---|---|
| 8 (as specified) | 835 | 10,983 | 5.10 / 7.85 ns |
| 4 (a nibble; two slots a byte) | 572 | 8,158 | 2.96 / 4.56 ns |
| 2 | 457 | 6,921 | 2.16 / 3.35 ns |
| 1 (`CRC1` only) | 325 | 5,611 | 1.63 / 2.49 ns |

`rtl/keyer_crc_steps.v` (a parameter on the restructured unit; datapath
only, no encoding proposed). The 64 flops are 3,135 um^2 of every row. Four
steps would give back most of the slow-corner slack for 2,800 um^2 less, at
two slots a byte instead of one; neither variant has a spec, a model or
tests.
