#!/bin/bash
# review/p3/d_direct_pass/equiv_off.sh [B4OFF]
# The sketch crossbar against keyer-s5's (NCORES = 3), with Yosys, the method of
# formal/equiv_core.sh: same flops by name (xs1, xs), $equiv on every output
# and flop bit, equiv_simple + equiv_induct, equiv_status -assert.
#   B4OFF = 1 (default): bit 4 of every PASS byte is 0 on both sides
#           -> must be EQUIVALENT (the bypass changes nothing until selected)
#   B4OFF = 0: PASS free -> must NOT be equivalent (control: the check can fail)
set -u
cd "$(dirname "$0")/../../.."
B=${1:-1}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/equiv_xbar.XXXXXX") || exit 2
trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP/gold" "$TMP/gate"
git show keyer-s5:src/keyer_xbar.v > "$TMP/gold/keyer_xbar.v" || exit 2
cp review/p3/d_direct_pass/rtl/keyer_xbar.v "$TMP/gate/keyer_xbar.v"
for side in gold gate; do
  cat > "$TMP/$side.ys" <<YS
read_verilog $TMP/$side/keyer_xbar.v review/p3/d_direct_pass/rtl/p3_xbar_wrap.v
hierarchy -check -top p3_xbar_wrap -chparam B4OFF $B
proc; flatten
opt_clean
tee -q -o $TMP/$side.state select -list t:\$*dff* %co:+[Q] w:* %i
select -set keep x:* t:\$*dff* %co:+[Q] w:* %i %u
rename -hide w:* @keep %d
opt_clean
rename p3_xbar_wrap $side
write_rtlil $TMP/$side.il
YS
  yosys -q -l "$TMP/$side.log" -s "$TMP/$side.ys" >/dev/null 2>&1 || { echo "Yosys failed ($side)"; tail -20 "$TMP/$side.log"; exit 2; }
done
diff "$TMP/gold.state" "$TMP/gate.state" || { echo "state mismatch"; exit 1; }
cat > "$TMP/equiv.ys" <<YS
read_rtlil $TMP/gold.il
read_rtlil $TMP/gate.il
equiv_make gold gate equiv
hierarchy -top equiv
opt_clean
equiv_simple -seq 2
equiv_induct -seq 2
tee -o $TMP/status.txt equiv_status
equiv_status -assert
YS
yosys -q -l "$TMP/equiv.log" -s "$TMP/equiv.ys" >/dev/null 2>&1; rc=$?
total=$(grep -oE "Found [0-9]+ \\\$equiv cells" "$TMP/status.txt" | grep -oE "[0-9]+" | head -1)
proven=$(grep -oE "[0-9]+ are proven" "$TMP/status.txt" | grep -oE "[0-9]+" | head -1)
echo "keyer_xbar keyer-s5 vs sketch, B4OFF=$B: $(wc -l < "$TMP/gold.state" | tr -d ' ') state signals; proven ${proven:-?} of ${total:-?}; yosys exit $rc"
if [ "${proven:-x}" = "${total:-y}" ] && [ "${total:-0}" -gt 0 ] && [ $rc -eq 0 ]; then echo "EQUIVALENT"; else
  grep -E "Unproven" "$TMP/status.txt" | head -4; echo "NOT EQUIVALENT"; exit 1; fi
