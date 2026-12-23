#!/bin/bash
# review/p1/equiv.sh IDEA_DIR TOP [FILES...]
# Sequential equivalence of module TOP built from the frozen sources (gold, keyer-s5)
# against the same module built with the files of IDEA_DIR laid over them (gate).
# The method is formal/equiv_core.sh's: both sides are read with -mem2reg and proc'ed,
# (flattened if TOP has submodules), internal wire names are hidden so that only ports
# and flop outputs are matched by name, then equiv_make / equiv_simple -seq 2 /
# equiv_induct -seq 2 / equiv_status -assert. What a pass proves: from equal values on
# every matched flop and equal inputs, every matched flop input and every output is equal
# (so, by induction from the common reset, the two modules are indistinguishable).
#   FILES     source files of TOP's hierarchy (default: TOP.v)
#   CHPARAM   e.g. "-chparam NCORES 3 -chparam MEM512 1"
#   STATE_DIFF=1  allow the two flop lists to differ (printed). A flop present on one
#             side only is then matched only if the other side has a wire of that name;
#             what is proved for it is that the wire equals the flop in every cycle.
#   KEEPW     extra wire names to keep visible on both sides (matched as equivalence points)
# Prints "proven P of T" and EQUIVALENT, exit 0; anything else exits non-zero.
. "$(dirname "$0")/common.sh"
IDEA=$1; TOP=$2; shift 2; FILES=${*:-$TOP.v}
G=$(frozen); T=$(overlay "$IDEA"); W=$P1TMP/eq_$(basename "$IDEA")_$TOP; rm -rf "$W"; mkdir -p "$W"
keep=""; for w in ${KEEPW:-}; do keep="$keep w:$w %u"; done
for side in gold gate; do
  D=$G; [ $side = gate ] && D=$T
  fl=""; for f in $FILES; do fl="$fl $D/$f"; done
  cat > "$W/$side.ys" <<YS
read_verilog -lib $D/RM_IHPSG13_1P_512x16_c2_bm_bist.v
read_verilog -lib $D/RM_IHPSG13_1P_256x16_c2_bm_bist.v
read_verilog -mem2reg -I$D $fl
hierarchy -check -top $TOP ${CHPARAM:-}
proc
flatten
opt_clean
tee -q -o $W/$side.state select -list t:\$*dff* %co:+[Q] w:* %i
select -set keep x:* t:\$*dff* %co:+[Q] w:* %i %u $keep
rename -hide w:* @keep %d
opt_clean
rename $TOP $side
write_rtlil $W/$side.il
YS
  "$YOSYS" -q -l "$W/$side.log" -s "$W/$side.ys" >/dev/null 2>&1 || { echo "equiv: yosys failed on the $side side"; tail -20 "$W/$side.log"; exit 2; }
  sed -e 's/^[a-z]*\///' "$W/$side.state" | sort > "$W/$side.state.s"
done
if ! diff "$W/gold.state.s" "$W/gate.state.s" > "$W/state.diff"; then
  echo "state differs (< frozen, > idea): $(grep -c '^<' "$W/state.diff") only frozen, $(grep -c '^>' "$W/state.diff") only idea"
  sed -n 1,12p "$W/state.diff"
  [ -n "${STATE_DIFF:-}" ] || { echo "proven 0 of 0 (state mismatch)"; exit 1; }
fi
cat > "$W/equiv.ys" <<YS
read_rtlil $W/gold.il
read_rtlil $W/gate.il
equiv_make gold gate equiv
hierarchy -top equiv
opt_clean
equiv_simple -seq 2
equiv_induct -seq 2
tee -o $W/status.txt equiv_status
equiv_status -assert
YS
start=$(date +%s)
heavy "$YOSYS" -q -l "$W/equiv.log" -s "$W/equiv.ys" >/dev/null 2>&1; rc=$?
secs=$(( $(date +%s) - start ))
total=$(grep -oE "Found [0-9]+ \\\$equiv cells" "$W/status.txt" | grep -oE "[0-9]+" | head -1)
proven=$(grep -E "Of those cells [0-9]+ are proven" "$W/status.txt" | grep -oE "[0-9]+ are proven" | grep -oE "[0-9]+" | head -1)
echo "$TOP: frozen vs $(basename "$IDEA"): $(wc -l < "$W/gold.state.s" | tr -d ' ') / $(wc -l < "$W/gate.state.s" | tr -d ' ') state signals; proven ${proven:-?} of ${total:-?} equivalence points, ${secs} s"
if [ -z "$total" ] || [ "$proven" != "$total" ] || [ "$total" -eq 0 ] || [ $rc -ne 0 ]; then
  echo "NOT PROVEN"; grep -E "Unproven" "$W/status.txt" | head -20; exit 1
fi
echo EQUIVALENT
