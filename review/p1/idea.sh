#!/bin/bash
# review/p1/idea.sh IDEA [MODULE...]
# Everything reported for one idea (review/p1/rtl/IDEA/): the equivalence proof of each
# changed MODULE against the frozen one (default: every module file in the directory),
# the chip's area with the baseline recipe and with `synth -flatten`, before and after,
# and the pre-layout longest path before and after. Baseline results are cached in $P1TMP.
. "$(dirname "$0")/common.sh"
IDEA=$1; shift; D=$P1/rtl/$IDEA
MODS=${*:-$(cd "$D" && ls *.v | sed 's/\.v$//')}
echo "## $IDEA: $(cd "$D" && ls | tr '\n' ' ')"
for m in $MODS; do "$P1/equiv.sh" "$D" $m | sed 's/^/  /'; done
O=$(overlay "$D")
for mode in flat synth; do
  [ -s "$P1TMP/base_$mode.sum" ] || "$P1/synth_chip.sh" $mode "$(frozen)" "$P1TMP/base_$mode" | tail -1 > "$P1TMP/base_$mode.sum"
  "$P1/synth_chip.sh" $mode "$O" "$P1TMP/${IDEA}_$mode" | tail -1 > "$P1TMP/${IDEA}_$mode.sum"
  python3 - "$P1TMP/base_$mode.sum" "$P1TMP/${IDEA}_$mode.sum" $mode <<'PY'
import re, sys
f = lambda p: [float(x) for x in re.findall(r'[\d.]+', open(p).read())[:3]]
b, a = f(sys.argv[1]), f(sys.argv[2])
print('  chip, %-5s recipe: cells %d -> %d (%+d), flops %d -> %d (%+d), area %.0f -> %.0f um^2 (%+.0f, %+.2f%%)' % (
    sys.argv[3], b[0], a[0], a[0] - b[0], b[1], a[1], a[1] - b[1], b[2], a[2], a[2] - b[2], 100 * (a[2] - b[2]) / b[2]))
PY
done
[ -s "$P1TMP/base_timing.sum" ] || "$P1/timing.sh" "$(frozen)" tt_um_ahan17x_keyer "$P1TMP/base_timing" > "$P1TMP/base_timing.sum"
"$P1/timing.sh" "$O" tt_um_ahan17x_keyer "$P1TMP/${IDEA}_timing" > "$P1TMP/${IDEA}_timing.sum"
sed 's/^/  longest path, frozen: /' "$P1TMP/base_timing.sum"; sed "s/^/  longest path, idea:   /" "$P1TMP/${IDEA}_timing.sum"
