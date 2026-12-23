#!/bin/bash
# review/p3/e_top2/equiv.sh VARIANT [MODULE [MASK]]
# Sequential equivalence, with Yosys, of a core of the frozen chip (gold, keyer-s5)
# against the sketch of VARIANT (A, B or AB; gate), by the method of
# formal/equiv_core.sh: same flops by name, an $equiv cell on every output and flop
# bit, equiv_simple, equiv_induct, equiv_status -assert.
#   MODULE  keyer_core (default) or keyer_s0_core
#   MASK    the constraint on the instruction word, applied to BOTH sides by replacing
#           the one line `wire [15:0] ir = imem_rdata;` (the core reads imem_rdata
#           nowhere else): a word the constraint excludes is replaced by NOP (F000).
#           For every input sequence that never presents an excluded word the masked
#           core is the core, so "masked gold = masked gate" is "gold = gate under the
#           constraint".
#             new   (default) no word is one of the encodings VARIANT defines
#                   -> must be EQUIVALENT
#             exec  the same, but only for words a thread executes (running and
#                   fetch valid, by any of the four thread-select copies, which are
#                   equal in every reachable state: formal S1); a word that is
#                   fetched and not executed is free -> shows which points depend on
#                   words that are not executed
#             none  no constraint -> must NOT be equivalent (control)
#             A, B  the encodings of that addition only (control when VARIANT is AB)
# The excluded encodings are written here as bit patterns, on purpose not through the
# sketch's header:
#   A: major C, bit 7 = 1, sub-opcode 0, 1 or 10 (SET CLR WRC with the T bit);
#      major D, sub-opcode 0, bit 5 = 1 (OUTR with the W bit)
#   B: major D, sub-opcode 2 to 5
. "$(dirname "$0")/common.sh"
V=$1; M=${2:-keyer_core}; MASK=${3:-new}
w=imem_rdata
HA="(($w[15:12] == 4'hC \&\& $w[7] \&\& ($w[11:8] == 4'd0 || $w[11:8] == 4'd1 || $w[11:8] == 4'd10)) || ($w[15:12] == 4'hD \&\& $w[8:6] == 3'd0 \&\& $w[5]))"
HB="($w[15:12] == 4'hD \&\& $w[8:6] >= 3'd2 \&\& $w[8:6] <= 3'd5)"
case "$V" in A) HV=$HA;; B) HV=$HB;; AB) HV="($HA || $HB)";; *) echo "VARIANT: A, B or AB"; exit 2;; esac
case "$MASK" in
  new) H=$HV;; exec) H="($HV \&\& (|(run_ok \& (sel_rf | sel_tm | sel_pc | sel_io))))";; none) H="1'b0";; A) H=$HA;; B) H=$HB;;
  *) echo "MASK: new, exec, none, A or B"; exit 2;;
esac
W="$T/equiv_${M}_${V}_$MASK"; rm -rf "$W"; mkdir -p "$W/gold" "$W/gate"
G=$(vdir frozen); S=$(vdir $V)
cp "$G"/*.vh "$W/gold/"; cp "$S"/*.vh "$W/gate/"
for side in gold gate; do
  src=$G; [ $side = gate ] && src=$S
  [ "$(grep -c '^    wire \[15:0\] ir   = imem_rdata;$' "$src/$M.v")" = 1 ] || { echo "ir line not found once in $src/$M.v"; exit 2; }
  sed "s/^    wire \[15:0\] ir   = imem_rdata;\$/    wire [15:0] ir   = $H ? 16'hF000 : imem_rdata;/" "$src/$M.v" > "$W/$side/$M.v"
  cat > "$W/$side.ys" <<YS
read_verilog -mem2reg -I$W/$side $W/$side/$M.v
hierarchy -check -top $M
proc
opt_clean
tee -q -o $W/$side.state select -list t:\$*dff* %co:+[Q] w:* %i
select -set keep x:* t:\$*dff* %co:+[Q] w:* %i %u
rename -hide w:* @keep %d
opt_clean
rename $M $side
write_rtlil $W/$side.il
YS
  heavy "$YOSYS" -q -l "$W/$side.log" -s "$W/$side.ys" >/dev/null 2>&1 || { echo "Yosys failed ($side)"; tail -20 "$W/$side.log"; exit 2; }
done
if ! diff "$W/gold.state" "$W/gate.state" > "$W/state.diff"; then
  echo "the state differs:"; cat "$W/state.diff"; echo "proven 0 of 0 (state mismatch)"; exit 1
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
proven=$(grep -oE "[0-9]+ are proven" "$W/status.txt" | grep -oE "[0-9]+" | head -1)
echo "$M $REF vs sketch $V, mask $MASK: $(wc -l < "$W/gold.state" | tr -d ' ') state signals matched by name; proven ${proven:-?} of ${total:-?} (output and flop bits), ${secs} s incl. lock wait"
if [ "${proven:-x}" = "${total:-y}" ] && [ "${total:-0}" -gt 0 ] && [ $rc -eq 0 ]; then echo "EQUIVALENT"
else echo "NOT EQUIVALENT; unproven points:"; grep -E "Unproven" "$W/status.txt" | sed 's/^ *//' | head -${EQUIV_SHOW:-6}; exit 1; fi
