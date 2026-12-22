#!/bin/bash
# SEMANTICS 19 (0.14, DECISIONS D-100 amending D-085): the 256-word tile
# (src/keyer_s0_*: tag keyer-s0's tile, renamed, with d100.patch) against
# keyer-s0's tile as tagged, on the same inputs, under D-100's one
# assumption: no host PC write lands in the cycle the other thread commits
# START on that thread. formal/legacy_s0/fix_gen.py builds the miter and
# states what is assumed and asserted (every pad, every flop, the memory
# ports on one shared memory).
#
#   formal/legacy_s0/fix.sh [bmc|prove|all|selftest]     (default all)
#
# bmc:   bounded model check from reset, FIX_BMC_DEPTH cycles (default 20;
#        FIX_ENGINE sets the sby engine line, default "smtbmc z3"). The race
#        itself is out of a short BMC's reach from reset (a CTRL write and a
#        PC1 write over SPI first, about 80 cycles; abc bmc3 took 16 s a
#        frame at frame 26): test/test_h3.py drives it at the pins.
# prove: k-induction, FIX_K steps (default 1): with every flop of one tile
#        equal to its namesake in the other as the invariant, an unbounded
#        proof
# selftest: the prove task (a) without the assumption (FIX_NOASSUME=1) and
#        (b) on a copy of src/ whose fix also redirects the fetch of a
#        running thread (`& ~running[sp]` dropped); each must FAIL, which
#        shows the assumption is needed and does not make the proof vacuous.
# Prints one verdict line per task, "FIX <task> PASS|FAIL|UNPROVEN|ERROR"
# (FAIL: a trace from reset; UNPROVEN: an induction counterexample), and
# exits non-zero unless every task run passed. Needs git (the tag), yowasp-sby
# (or sby), yosys and z3. Work directory formal/legacy_s0/build/.
set -u
SELF=$(cd "$(dirname "$0")" && pwd)/$(basename "$0")
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
B=$HERE/build${FIX_BUILD_SUFFIX:-}
WHAT=${1:-all}
BMC=${FIX_BMC_DEPTH:-20}
K=${FIX_K:-1}
if command -v yowasp-sby >/dev/null 2>&1; then SBY=yowasp-sby
elif command -v sby >/dev/null 2>&1; then SBY=sby
else echo "fix: no sby"; exit 2; fi
SRC=${FIX_SRC:-$ROOT/src}

if [ "$WHAT" = selftest ]; then
  status=0
  out=$(FIX_NOASSUME=1 FIX_BUILD_SUFFIX=_noassume "$SELF" prove 2>&1)
  if echo "$out" | grep -qE "^FIX prove (FAIL|UNPROVEN)"; then
    echo "FIX selftest no-assumption FAIL as expected: $(echo "$out" | grep -m1 -o 'failed assertion.*')"
  else echo "FIX selftest no-assumption: expected FAIL, got: $(echo "$out" | grep '^FIX')"; status=1; fi
  M=$(mktemp -d "${TMPDIR:-/tmp}/fix_mut.XXXXXX")
  cp "$ROOT"/src/keyer_s0_*.v "$ROOT"/src/keyer_s0_isa.vh "$M"/
  perl -pi -e 's/\(host_pc_we\[sp\] & ~running\[sp\] & osel_pc\[sp\]\)/(host_pc_we[sp] & osel_pc[sp])/' "$M/keyer_s0_core.v"
  if cmp -s "$M/keyer_s0_core.v" "$ROOT/src/keyer_s0_core.v"; then echo "FIX selftest running: mutation did not apply"; status=1
  else
    out=$(FIX_SRC="$M" FIX_BUILD_SUFFIX=_mut "$SELF" prove 2>&1)
    if echo "$out" | grep -qE "^FIX prove (FAIL|UNPROVEN)"; then
      echo "FIX selftest running FAIL as expected: $(echo "$out" | grep -m1 -o 'failed assertion.*')"
    else echo "FIX selftest running: expected FAIL, got: $(echo "$out" | grep '^FIX')"; status=1; fi
  fi
  rm -rf "$M"
  exit $status
fi

git -C "$ROOT" rev-parse -q --verify "keyer-s0^{commit}" >/dev/null ||
  { echo "fix: no tag keyer-s0 in this checkout (git fetch origin tag keyer-s0)"; exit 2; }
rm -rf "$B" && mkdir -p "$B/n" "$B/o" "$B/tag"
for m in fifo pins core host capture ser tile; do cp "$SRC/keyer_s0_$m.v" "$B/n/" || exit 2; done
cp "$SRC/keyer_s0_isa.vh" "$B/n/" || exit 2
# keyer-s0's tile as tagged (no fix), renamed a second time so that both
# tiles can be read in one Yosys session
"$HERE/make.sh" --tag "$B/tag" >/dev/null || exit 2
for f in "$B"/tag/keyer_s0_*; do
  g=$(basename "$f" | sed 's/^keyer_s0_/keyer_g0_/')
  perl -pe 's/\bkeyer_s0_/keyer_g0_/g; s/\bKEYER_S0_/KEYER_G0_/g' "$f" > "$B/o/$g"
done
python3 "$HERE/fix_gen.py" "$B" || exit 2

cat > "$B/fix.sby" <<SBY
[tasks]
bmc
prove

[options]
bmc: mode bmc
bmc: depth $BMC
prove: mode prove
prove: depth $K

[engines]
${FIX_ENGINE:-smtbmc z3}

[script]
read_verilog -mem2reg -I. $(for m in fifo pins core host capture ser tile; do printf 'keyer_s0_%s.v ' $m; done)
read_verilog -mem2reg -I. $(for m in fifo pins core host capture ser tile; do printf 'keyer_g0_%s.v ' $m; done)
read_verilog stubs.v
read_verilog -sv fix_top.v
hierarchy -check -top fix_top
proc
flatten
script connect.ys
prep -top fix_top
check -assert

[files]
$B/n/keyer_s0_isa.vh
$B/o/keyer_g0_isa.vh
$(for m in fifo pins core host capture ser tile; do echo "$B/n/keyer_s0_$m.v"; echo "$B/o/keyer_g0_$m.v"; done)
$B/stubs.v
$B/fix_top.v
$B/connect.ys
SBY

status=0
for t in bmc prove; do
  [ "$WHAT" = all ] || [ "$WHAT" = "$t" ] || continue
  start=$(date +%s)
  out=$(cd "$B" && $SBY -f fix.sby $t 2>&1)
  secs=$(( $(date +%s) - start ))
  if echo "$out" | grep -q "DONE (PASS"; then v=PASS
  elif echo "$out" | grep -q "DONE (FAIL"; then v=FAIL; status=1
  elif echo "$out" | grep -q "returned FAIL for induction"; then v=UNPROVEN; status=1
  else v=ERROR; status=1; echo "$out" | tail -15; fi
  [ $v != PASS ] && [ $v != ERROR ] && echo "$out" | grep -E "failed assertion" | head -10
  echo "FIX $t $v (${secs} s; bmc depth $BMC, induction k $K)"
done
exit $status
