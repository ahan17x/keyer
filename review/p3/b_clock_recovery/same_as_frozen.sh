#!/bin/sh
# Review part 3b: the sketch against the frozen engine on the same line
# signals (byte and status logs of rxsim compared, cycle for cycle):
#   - with FK = 1 the sketch's Manchester receiver is the frozen one;
#   - with the sketch's default filter the NRZI receiver (mode 1) is untouched;
#   - the NRZI receiver of tiles 1 and 2 (keyer_s0_ser) is tile 0's.
# Simulation evidence over the cases below, not a proof.
# Usage: CR_VARIANTS="k1:1:1" review/p3/b_clock_recovery/build.sh OUT; review/p3/b_clock_recovery/same_as_frozen.sh OUT
set -eu
OUT=${1:-${OUT:-${TMPDIR:-/tmp}/keyer_p3b}}
n=0; bad=0
cmp2() {  # variant, rxsim args...
    v=$1; shift
    n=$((n + 1))
    "$OUT/rxsim_frozen" "$@" --log "$OUT/a.log" > "$OUT/a.out"
    "$OUT/rxsim_$v" "$@" --log "$OUT/b.log" > "$OUT/b.out"
    if cmp -s "$OUT/a.log" "$OUT/b.log" && cmp -s "$OUT/a.out" "$OUT/b.out"; then :; else echo "DIFF $v $*"; bad=$((bad + 1)); fi
}
for seed in 1 2 3; do
    for ppm in 0 200 -200 150000 -200000; do
        for j in "--uni 0" "--uni 6" "--uni 12" "--bin 9" "--dcd 18" "--dcd -18" "--gauss 5"; do
            cmp2 cr_k1 --mode eth --len 64 --frames 200 --seed $seed --ppm $ppm $j
            cmp2 cr_k1 --mode eth --T 2 --clk 40 --len 64 --frames 100 --seed $seed --ppm $ppm $j
            cmp2 cr_k1 --mode eth --T 1 --clk 20 --len 64 --frames 100 --seed $seed --ppm $ppm $j
            cmp2 cr_k1 --mode eth --T 8 --clk 160 --len 64 --frames 100 --seed $seed --ppm $ppm $j
        done
    done
    for ppm in 0 15000 -15000 68000 -72000; do
        for j in "--alt 0" "--alt 100" "--uni 150" "--pair 120"; do
            cmp2 cr --mode usb --kind data --len 8 --frames 200 --seed $seed --ppm $ppm $j
            cmp2 cr --mode usb --kind data --len 8 --ones --frames 200 --seed $seed --ppm $ppm $j
            cmp2 cr --mode usb --kind token --frames 200 --seed $seed --ppm $ppm $j
            cmp2 s0 --mode usb --kind data --len 8 --ones --frames 200 --seed $seed --ppm $ppm $j
            cmp2 s0 --mode usb --kind token --frames 200 --seed $seed --ppm $ppm $j
        done
    done
done
echo "$n comparisons, $bad differ"
[ "$bad" = 0 ]
