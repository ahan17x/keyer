#!/bin/bash
# review/p3/d_direct_pass/run_tb.sh  -- the bench tb_direct.v on three builds (Icarus)
set -u
cd "$(dirname "$0")/../../.."
TMP=$(mktemp -d "${TMPDIR:-/tmp}/tb_direct.XXXXXX") || exit 2
trap 'rm -rf "$TMP"' EXIT
git show keyer-s5:src/keyer_xbar.v | sed 's/^module keyer_xbar /module keyer_xbar_s5 /' > "$TMP/keyer_xbar_s5.v"
grep -q '^module keyer_xbar_s5 ' "$TMP/keyer_xbar_s5.v" || { echo "rename failed"; exit 2; }
rc=0
for b in "8 16383" "16 16383" "8 768"; do
  set -- $b
  iverilog -g2005 -Ptb_direct.DSRC=$1 -Ptb_direct.DMASK=$2 -o "$TMP/tb" \
      review/p3/d_direct_pass/tb_direct.v review/p3/d_direct_pass/rtl/keyer_xbar.v "$TMP/keyer_xbar_s5.v" || { rc=1; continue; }
  vvp -n "$TMP/tb" | tee "$TMP/out"; grep -q ': PASS$' "$TMP/out" || rc=1
done
exit $rc
