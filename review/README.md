# review/: scripts and scratch files behind docs/REVIEW.md

Everything here belongs to the independent review on branch `review`
(2026-12-23). Nothing under `src/`, `fw/`, `tools/`, `test/`, `formal/` or
`synth/` is changed by it: the chip is frozen at tag `keyer-s5`
(= `rtl-freeze` = ff7279b). Scratch copies of RTL live in `review/rtl/` and
are never read by `info.yaml`, the test Makefile or any workflow.

## Layout

| Directory | Part of REVIEW.md | Contents |
|---|---|---|
| `review/p1/` | 1. Area and timing | synthesis scripts, per-idea scratch RTL, equivalence scripts, results |
| `review/p2/` | 2. Firmware evidence | measurement scripts over `fw/` at `origin/fw`, their output tables |
| `review/p3/` | 3. Candidates | per candidate: spec note, RTL sketch, synthesis and simulation scripts |
| `review/p4/` | 4. Reading as a judge | notes and the commands that check each claim |

## Reproducing

All commands run from the repository root unless a script says otherwise.

```sh
# the liberty the repo's synth/README.md names (IHP Open PDK, branch dev;
# the review used commit a1101c1ac598, typ file sha256 34163f3e7de9...)
git clone --depth 1 --filter=blob:none --sparse -b dev https://github.com/IHP-GmbH/IHP-Open-PDK.git ihp-pdk
(cd ihp-pdk && git sparse-checkout set --no-cone '/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/*')
export LIB=$PWD/ihp-pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib

# the last layout run's reports (about 2.7 GB unpacked)
python3 scripts/gds_report.py 51012864700 --dir "$RUN"     # RUN = any scratch directory
```

Scripts take `LIB` and `RUN` from the environment and read frozen sources
with `git show keyer-s5:src/...`, firmware with `git show origin/fw:fw/...`,
so they give the same answer on any checkout that has the tags and branches.

Tool versions used: Yosys 0.71+post (5628c1324), Icarus Verilog and
Verilator from Homebrew, Python 3.
