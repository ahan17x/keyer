#!/bin/bash
# review/p3/e_top2/run_tb.sh VARIANT [MODULE [TRIALS [SEED]]]
# The self-checking testbench tb/tb_top2.v (Icarus) on the sketch of VARIANT (A, B, AB)
# against the frozen core. MODULE: keyer_core (default) or keyer_s0_core.
# Prints the testbench's summary; exit 0 iff it prints PASS.
. "$(dirname "$0")/common.sh"
V=$1; M=${2:-keyer_core}; N=${3:-300}; SEED=${4:-1}
W="$T/tb_${M}_$V"; rm -rf "$W"; mkdir -p "$W"
G=$(vdir frozen); S=$(vdir $V)
sed "s/^module $M /module ${M}_frozen /" "$G/$M.v" > "$W/${M}_frozen.v"
grep -q "^module ${M}_frozen " "$W/${M}_frozen.v" || { echo "could not rename the frozen module"; exit 2; }
sed "s/\`TB_RIG/tb_rig/; s/\`TB_CORE/$M/" "$HERE/tb/tb_rig.v" > "$W/tb_rig.v"
sed "s/\`TB_RIG/tb_rig_frozen/; s/\`TB_CORE/${M}_frozen/" "$HERE/tb/tb_rig.v" > "$W/tb_rig_frozen.v"
D="-DTRIALS=$N -DSEED=$SEED"
case $V in A) D="$D -DHAVE_A";; B) D="$D -DHAVE_B";; *) D="$D -DHAVE_A -DHAVE_B";; esac
[ $M = keyer_s0_core ] && D="$D -DTB_S0"
iverilog -g2005 $D -I"$S" -s tb_top2 -o "$W/tb.vvp" \
  "$HERE/tb/tb_top2.v" "$W/tb_rig.v" "$W/tb_rig_frozen.v" "$S/$M.v" "$W/${M}_frozen.v" "$G/keyer_pins.v" 2> "$W/compile.log" \
  || { echo "iverilog failed"; head -30 "$W/compile.log"; exit 2; }
head -5 "$W/compile.log"
heavy vvp -N "$W/tb.vvp" > "$W/run.log" 2>&1
echo "== $M, sketch $V, $N trials per kind and mode, seed $SEED"
cat "$W/run.log"
grep -q '^PASS$' "$W/run.log"
