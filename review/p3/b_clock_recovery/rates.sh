#!/bin/sh
# Review part 3b: failed frames at fixed jitter levels, frozen receiver against
# the sketch (FK = 16, the default, and FK = 8), 10BASE-T at +200 ppm, fixed seed.
# Usage: CR_VARIANTS="k8:8:1" review/p3/b_clock_recovery/build.sh OUT; review/p3/b_clock_recovery/rates.sh OUT
set -eu
OUT=${1:-${OUT:-${TMPDIR:-/tmp}/keyer_p3b}}
printf 'jitter\tframe\tfrozen\tsketch FK=16\tsketch FK=8\n'
for j in "--uni 8" "--uni 10" "--uni 12" "--uni 14" "--gauss 2" "--gauss 3" "--gauss 4" "--gauss 5" \
         "--bin 8" "--bin 9" "--dcd 16" "--dcd 18"; do
    for lf in "64 2000" "1518 100"; do
        set -- $lf
        row="$j ns\t$1 B"
        for v in frozen cr cr_k8; do
            r=$("$OUT/rxsim_$v" --mode eth --len "$1" --frames "$2" --seed 20261223 --ppm 200 $j)
            f=${r##*fail=}
            row="$row\t$f/$2"
        done
        printf '%b\n' "$row"
    done
done
