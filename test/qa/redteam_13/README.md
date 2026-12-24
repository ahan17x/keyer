# Red team 13: the timing proofs (formal/timing), Q-009 item 4

A fresh subagent given only docs/PROOFS.md, formal/timing/, SEMANTICS, isa.md
and src/ planted 18 bugs of its own (each on both tile kinds) and asked whether
the proof suite rejects them. `report.md` is its full report; `mutants.diff`
the edits; `results.log` every verdict.

- 8 caught by the suite (every core mutant that breaks the theorem's own text).
- 10 not caught, each shown wrong by a check that passes on the frozen RTL and
  fails on the mutant: `harness/formal/timing/tile_glue.sv` (tasks tile_G,
  s0tile_G), `pins_exact.sv` (pins_X, s0pins_X), and a `Q_R` block in this
  copy of `core_props.sv` (core_R, s0core_R); five also fail a whole-tile
  Icarus simulation (`sim/`).

Rerun (needs yosys, abc and yowasp/sby as the suite does; a few minutes):

    W=$(mktemp -d); cd "$W"
    H=<repo>/test/qa/redteam_13/harness/formal/timing
    python3 $H/rt.py --frozen tile_G s0tile_G pins_X s0pins_X core_R s0core_R   # all PASS
    python3 $H/rt.py --mut t_pin_pipe tile_F tile_G      # tile_F PASS (the suite), tile_G FAIL
    bash <repo>/test/qa/redteam_13/harness/runall.sh     # every mutant, about 25 min
    cd <repo>/test/qa/redteam_13/sim && bash simtest.sh TEST_PIN pin.hex frozen t_pin_pipe

Run rt.py from any directory except harness/formal/timing (report G11).
