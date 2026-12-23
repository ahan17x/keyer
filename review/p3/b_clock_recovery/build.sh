#!/bin/sh
# Review part 3b: build the receive-tolerance harness (tb/rxsim.cpp) around
#   frozen : keyer_ser + keyer_pins          (tile 0) at tag keyer-s5
#   s0     : keyer_s0_ser + keyer_s0_pins    (tiles 1, 2) at tag keyer-s5
#   cr     : rtl/keyer_ser_cr.v + keyer_pins (the sketch of this section)
# Usage: review/p3/b_clock_recovery/build.sh [OUT]   (from the repository root)
# OUT defaults to $TMPDIR/keyer_p3b; nothing is written inside the repository.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
OUT=${1:-${OUT:-${TMPDIR:-/tmp}/keyer_p3b}}
REF=${REF:-keyer-s5}
mkdir -p "$OUT/frozen"
for f in keyer_ser.v keyer_pins.v keyer_s0_ser.v keyer_s0_pins.v; do
    git -C "$ROOT" show "$REF:src/$f" > "$OUT/frozen/$f"
done
build() {  # name, defines..., sources
    name=$1; shift
    verilator --cc --exe --build -O3 --x-assign 0 --x-initial 0 -Wno-fatal \
        --top-module rx_dut -Mdir "$OUT/obj_$name" -o "rxsim_$name" "$@" \
        "$HERE/tb/rx_dut.v" "$HERE/tb/rxsim.cpp" > "$OUT/build_$name.log" 2>&1 \
        || { cat "$OUT/build_$name.log"; exit 1; }
    cp "$OUT/obj_$name/rxsim_$name" "$OUT/rxsim_$name"
}
build frozen -DSER_MOD=keyer_ser -DPINS_MOD=keyer_pins "$OUT/frozen/keyer_ser.v" "$OUT/frozen/keyer_pins.v"
build s0 -DS0 -DSER_MOD=keyer_s0_ser -DPINS_MOD=keyer_s0_pins "$OUT/frozen/keyer_s0_ser.v" "$OUT/frozen/keyer_s0_pins.v"
if [ -f "$HERE/rtl/keyer_ser_cr.v" ]; then
    build cr -DSER_MOD=keyer_ser_cr -DPINS_MOD=keyer_pins "$HERE/rtl/keyer_ser_cr.v" "$OUT/frozen/keyer_pins.v"
    # other filter settings, for the comparison table: CR_VARIANTS="name:FK:FW ..."
    for v in ${CR_VARIANTS:-}; do
        nm=${v%%:*}; r=${v#*:}; fk=${r%%:*}; fw=${r#*:}
        build "cr_$nm" -DSER_MOD=keyer_ser_cr "-DSER_PARAMS=#(.FK($fk),.FW($fw))" -DPINS_MOD=keyer_pins \
            "$HERE/rtl/keyer_ser_cr.v" "$OUT/frozen/keyer_pins.v"
    done
fi
echo "built in $OUT: $(cd "$OUT" && ls rxsim_* | tr '\n' ' ')"
