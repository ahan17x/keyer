#!/bin/bash
# Part 3a: sequential equivalence of a keyer_crc.v against origin/s3a's, with
# Yosys, the way formal/equiv_core.sh does it for the core: same flops by
# name, internal wires hidden, an $equiv cell on every output and flop bit,
# equiv_simple then equiv_induct, equiv_status -assert.
#
#   bash review/p3/a_crc/equiv.sh [GATE_FILE]      (from the repository root)
#
# gold: git show origin/s3a:src/keyer_crc.v
# gate: GATE_FILE (default review/p3/a_crc/rtl/keyer_crc.v)
# Prints "proven P of T" and exits non-zero unless P = T and T > 0.
set -u
cd "$(dirname "$0")/../../.."
GATE=${1:-review/p3/a_crc/rtl/keyer_crc.v}
TMP=$(mktemp -d "${TMPDIR:-/tmp}/equiv_crc.XXXXXX") || exit 2
[ -n "${EQUIV_KEEP:-}" ] && echo "work directory $TMP" || trap 'rm -rf "$TMP"' EXIT
mkdir "$TMP/gold" "$TMP/gate"
git show origin/s3a:src/keyer_crc.v > "$TMP/gold/keyer_crc.v" || exit 2
cp "$GATE" "$TMP/gate/keyer_crc.v" || exit 2
for side in gold gate; do
  cat > "$TMP/$side.ys" <<EOF
read_verilog $TMP/$side/keyer_crc.v
hierarchy -check -top keyer_crc
proc
opt_clean
tee -q -o $TMP/$side.state select -list t:\$*dff* %co:+[Q] w:* %i
select -set keep x:* t:\$*dff* %co:+[Q] w:* %i %u
rename -hide w:* @keep %d
opt_clean
rename keyer_crc $side
write_rtlil $TMP/$side.il
EOF
  yosys -q -l "$TMP/$side.log" -s "$TMP/$side.ys" >/dev/null 2>&1 ||
    { echo "Yosys failed on the $side side:"; tail -20 "$TMP/$side.log"; exit 2; }
done
if ! diff "$TMP/gold.state" "$TMP/gate.state"; then
  echo "proven 0 of 0 (state mismatch)"; exit 1
fi
cat > "$TMP/equiv.ys" <<EOF
read_rtlil $TMP/gold.il
read_rtlil $TMP/gate.il
equiv_make gold gate equiv
hierarchy -top equiv
opt_clean
equiv_simple -seq 2
equiv_induct -seq 2
tee -o $TMP/status.txt equiv_status
equiv_status -assert
EOF
start=$(date +%s)
yosys -q -l "$TMP/equiv.log" -s "$TMP/equiv.ys" >/dev/null 2>&1; rc=$?
secs=$(( $(date +%s) - start ))
line=$(grep -E "Of those cells [0-9]+ are proven and [0-9]+ are unproven" "$TMP/status.txt" | head -1)
total=$(grep -oE "Found [0-9]+ \\\$equiv cells" "$TMP/status.txt" | grep -oE "[0-9]+" | head -1)
proven=$(echo "$line" | grep -oE "[0-9]+ are proven" | grep -oE "[0-9]+")
echo "keyer_crc at origin/s3a vs $GATE: $(wc -l < "$TMP/gold.state" | tr -d ' ') state signals matched by name"
echo "proven ${proven:-?} of ${total:-?} (equivalence points: output and flop bits), ${secs} s, yosys exit $rc"
if [ "${proven:-x}" != "${total:-y}" ] || [ "${total:-0}" -eq 0 ] || [ $rc -ne 0 ]; then
  grep -E "Unproven" "$TMP/status.txt" | head -10
  echo "NOT EQUIVALENT"; exit 1
fi
echo "EQUIVALENT"
