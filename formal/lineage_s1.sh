#!/bin/bash
# SEMANTICS 17 (D-072, D-074, D-100): the 0.7 tile (src/) against the 0.6.1
# tile (tag keyer-s0 as tagged, renamed by `formal/legacy_s0/make.sh --tag`
# into the build directory; src/keyer_s0_* carry D-100's fix and are not
# 0.6.1) on the same inputs, under the lineage constraint written as
# assumptions on the 0.7 tile.
# formal/lineage/gen.py builds the miter and states what is assumed and
# asserted (pads, state correspondence of every flop, memory ports).
#
#   formal/lineage_s1.sh [bmc|prove|all|selftest]     (default all)
#
# bmc:   bounded model check from reset, LINEAGE_BMC_DEPTH cycles (default 24)
# prove: k-induction, LINEAGE_K steps (default 1): with the state
#        correspondence as the invariant, an unbounded proof
# selftest: the prove task on two mutated copies of the 0.7 sources, each a
#        difference inside the constraint (RDLR returns bit 9 set; PC0's
#        second read byte is 1), and on the sources as they are without
#        constraint 8 (LINEAGE_NOA10=1, D-100); each must FAIL, which shows
#        the assumptions do not make the proof vacuous and constraint 8 is
#        needed.
# Prints one verdict line per task, "LINEAGE <task> PASS|FAIL|UNPROVEN|ERROR"
# (FAIL: a trace from reset; UNPROVEN: an induction counterexample), and
# exits non-zero unless every task run passed. Needs yowasp-sby (or sby),
# yosys and z3. Work directory formal/lineage/build/.
set -u
SELF=$(cd "$(dirname "$0")" && pwd)/$(basename "$0")
cd "$(dirname "$0")"
ROOT=$(cd .. && pwd)
B=lineage/build
WHAT=${1:-all}
BMC=${LINEAGE_BMC_DEPTH:-24}
K=${LINEAGE_K:-1}
if command -v yowasp-sby >/dev/null 2>&1; then SBY=yowasp-sby
elif command -v sby >/dev/null 2>&1; then SBY=sby
else echo "lineage: no sby"; exit 2; fi
SRC=${LINEAGE_SRC:-$ROOT/src}
if [ "$WHAT" = selftest ]; then
  status=0
  for m in core:"s/wr_val = \{7'd0, lr_cur\}/wr_val = {7'd1, lr_cur}/" \
           host:"s/rd_byte = byte_idx\[0\] \? pc0\[7:0\] : \{7'd0, pc0\[8\]\}/rd_byte = byte_idx[0] ? pc0[7:0] : 8'd1/"; do
    mod=${m%%:*}; expr=${m#*:}
    M=$(mktemp -d "${TMPDIR:-/tmp}/lineage_mut.XXXXXX")
    cp "$ROOT"/src/keyer_*.v "$ROOT"/src/keyer_isa.vh "$M"/
    perl -pi -e "$expr" "$M/keyer_$mod.v"
    if cmp -s "$M/keyer_$mod.v" "$ROOT/src/keyer_$mod.v"; then echo "LINEAGE selftest $mod: mutation did not apply"; status=1; continue; fi
    out=$(LINEAGE_SRC="$M" "$SELF" prove 2>&1)
    if echo "$out" | grep -qE "^LINEAGE prove (FAIL|UNPROVEN)"; then echo "LINEAGE selftest $mod FAIL as expected: $(echo "$out" | grep -m1 -o 'failed assertion.*')"
    else echo "LINEAGE selftest $mod: expected FAIL, got: $(echo "$out" | grep '^LINEAGE')"; status=1; fi
    rm -rf "$M"
  done
  out=$(LINEAGE_NOA10=1 "$SELF" prove 2>&1)
  if echo "$out" | grep -qE "^LINEAGE prove (FAIL|UNPROVEN)"; then echo "LINEAGE selftest no-constraint-8 FAIL as expected: $(echo "$out" | grep -m1 -o 'failed assertion.*')"
  else echo "LINEAGE selftest no-constraint-8: expected FAIL, got: $(echo "$out" | grep '^LINEAGE')"; status=1; fi
  exit $status
fi
rm -rf "$B" && mkdir -p "$B"
OLD=$ROOT/formal/$B/legacy
legacy_s0/make.sh --tag "$OLD" >/dev/null || { echo "lineage: cannot write tag keyer-s0's tile (git fetch origin tag keyer-s0)"; exit 2; }
LINEAGE_SRC="$SRC" LINEAGE_OLD="$OLD" python3 lineage/gen.py "$ROOT/formal/$B" || exit 2

cat > "$B/lineage.sby" <<SBY
[tasks]
bmc
prove

[options]
bmc: mode bmc
bmc: depth $BMC
prove: mode prove
prove: depth $K

[engines]
smtbmc z3

[script]
read_verilog -mem2reg -Isrc keyer_fifo.v keyer_pins.v keyer_core.v keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v
read_verilog -mem2reg -Ilegacy keyer_s0_fifo.v keyer_s0_pins.v keyer_s0_core.v keyer_s0_host.v keyer_s0_capture.v keyer_s0_ser.v keyer_s0_tile.v
read_verilog imem_stubs.v
read_verilog -sv lineage_top.v
hierarchy -check -top lineage_top
proc
flatten
script connect.ys
prep -top lineage_top
check -assert

[files]
src/keyer_isa.vh $SRC/keyer_isa.vh
legacy/keyer_s0_isa.vh $OLD/keyer_s0_isa.vh
$(for f in keyer_fifo keyer_pins keyer_core keyer_host keyer_capture keyer_ser keyer_tile; do echo "$SRC/$f.v"; done)
$(for f in fifo pins core host capture ser tile; do echo "$OLD/keyer_s0_$f.v"; done)
$ROOT/formal/lineage/imem_stubs.v
$ROOT/formal/$B/lineage_top.v
$ROOT/formal/$B/connect.ys
SBY

status=0
for t in bmc prove; do
  [ "$WHAT" = all ] || [ "$WHAT" = "$t" ] || continue
  start=$(date +%s)
  out=$(cd "$B" && $SBY -f lineage.sby $t 2>&1)
  secs=$(( $(date +%s) - start ))
  if echo "$out" | grep -q "DONE (PASS"; then v=PASS
  elif echo "$out" | grep -q "DONE (FAIL"; then v=FAIL; status=1
  elif echo "$out" | grep -q "returned FAIL for induction"; then v=UNPROVEN; status=1
  else v=ERROR; status=1; echo "$out" | tail -15; fi
  [ $v != PASS ] && [ $v != ERROR ] && echo "$out" | grep -E "failed assertion" | head -10
  echo "LINEAGE $t $v (${secs} s; bmc depth $BMC, induction k $K)"
done
exit $status
