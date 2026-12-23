#!/bin/bash
# review/p3/e_top2/tb_selftest.sh: the testbench must FAIL on a broken sketch.
# Five one-line faults in rtl/AB/keyer_core.v, each run with 40 trials per kind and mode.
. "$(dirname "$0")/common.sh"
AB=$(vdir AB); rc=0
mut() {  # mut NAME 'sed expression'
  local d="$T/src_$1"; rm -rf "$d"; cp -R "$AB" "$d"
  sed -i.bak "$2" "$d/keyer_core.v"
  if cmp -s "$d/keyer_core.v" "$d/keyer_core.v.bak"; then echo "$1: the fault did not apply"; rc=1; return; fi
  rm "$d/keyer_core.v.bak"
  if bash "$HERE/run_tb.sh" "$1" keyer_core 40 > "$T/selftest_$1.out" 2>&1; then echo "$1: NOT DETECTED ($3)"; rc=1
  else echo "$1: detected, $(grep -c '^ERROR' "$T/selftest_$1.out") errors shown, $(grep -oE 'FAIL: [0-9]+ errors' "$T/selftest_$1.out") ($3)"; fi
}
mut m1 's/^            pin_valid = pin_valid \& tm_reached;$//'                 "the pin is written from a blocked slot"
mut m2 's/^            wr_en = wr_en \& tm_reached; z_we = z_we \& tm_reached;$//' "register and Z written from a blocked slot"
mut m3 "s/ir\[\`KEYER_PIN_K_MSB:\`KEYER_PIN_K_LSB\]} + 3'd1;/ir[\`KEYER_PIN_K_MSB:\`KEYER_PIN_K_LSB]} + 3'd2;/" "k is one too large in major PIN"
mut m4 "s/wr_val = {A\[14:0\], lv}; z_we/wr_val = {A[14:0], C}; z_we/"           "SHLI shifts C in, not the pin"
mut m5 "s/^        if (tw) begin$/        if (tw \& ~tm_pinr) begin/"            "the W bit of major PINR is ignored"
exit $rc
