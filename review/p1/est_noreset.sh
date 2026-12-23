#!/bin/bash
# review/p1/est_noreset.sh
# NOT an idea and NOT behaviour-preserving: a measurement. What the synchronous reset
# costs in gates: the chip synthesised (baseline recipe) with the top's rst_n replaced by
# constant 1 at the three places it enters the hierarchy, so every `if (!rst_n)` branch
# folds away. An upper bound on the logic a reset through the flops' RESET_B pin would
# save (CLAUDE.md requires the synchronous reset; nothing here proposes changing it).
. "$(dirname "$0")/common.sh"
O="$P1TMP/ov_est_noreset"; rm -rf "$O"; mkdir -p "$O"; cp "$(frozen)"/* "$O"/
n=$(grep -c '\.rst_n *(rst_n)' "$O/tt_um_ahan17x_keyer.v")
[ "$n" = 3 ] || { echo "expected 3 uses of rst_n in the top, found $n"; exit 2; }
sed -i.bak -E "s/\.rst_n( *)\(rst_n\)/.rst_n\1(1'b1)/" "$O/tt_um_ahan17x_keyer.v"
[ -s "$P1TMP/base_flat.sum" ] || "$P1/synth_chip.sh" flat "$(frozen)" "$P1TMP/base_flat" | tail -1 > "$P1TMP/base_flat.sum"
echo "frozen:        $(cat "$P1TMP/base_flat.sum")"
echo "rst_n = 1:     $("$P1/synth_chip.sh" flat "$O" "$P1TMP/est_noreset_flat" | tail -1)"
