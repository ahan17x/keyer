#!/bin/sh
# Receive-tolerance harness (docs/RX_TOLERANCE.md): build rxsim (rxsim.cpp,
# Verilator 5) around the chip's own files in src/, as they are:
#   rxsim_frozen : keyer_pins + keyer_ser          (tile 0)
#   rxsim_s0     : keyer_s0_pins + keyer_s0_ser    (tiles 1 and 2)
# and, when Icarus is installed, the replay benches tools/test_rx_tolerance.py
# uses to check the Verilator results against Icarus.
# Adapted from the design review's review/p3/b_clock_recovery/build.sh
# (an independent design review of the frozen chip, 2026-12-23), which read the files from tag
# keyer-s5; src/ equals that tag for these four files.
# Usage: sh test/rx_tolerance/build.sh OUT   (OUT is created; nothing is
# written inside the repository)
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$(cd "$HERE/../../src" && pwd)
OUT=${1:?usage: build.sh OUT}
mkdir -p "$OUT"
build() {  # name, defines..., sources
    name=$1; shift
    # -ffp-contract=off: no fused multiply-add, so the line model computes the
    # same edge times on every CPU (rxsim.cpp header).
    verilator --cc --exe --build -j 0 -O3 --x-assign 0 --x-initial 0 -Wno-fatal \
        -CFLAGS -ffp-contract=off \
        --top-module rx_dut -Mdir "$OUT/obj_$name" -o "rxsim_$name" "$@" \
        "$HERE/rx_dut.v" "$HERE/rxsim.cpp" > "$OUT/build_$name.log" 2>&1 \
        || { cat "$OUT/build_$name.log"; exit 1; }
    cp "$OUT/obj_$name/rxsim_$name" "$OUT/rxsim_$name"
}
build frozen -DSER_MOD=keyer_ser -DPINS_MOD=keyer_pins "$SRC/keyer_ser.v" "$SRC/keyer_pins.v"
build s0 -DS0 -DSER_MOD=keyer_s0_ser -DPINS_MOD=keyer_s0_pins "$SRC/keyer_s0_ser.v" "$SRC/keyer_s0_pins.v"
if command -v iverilog > /dev/null; then
    iverilog -g2005 -o "$OUT/replay_frozen.vvp" -DSER_MOD=keyer_ser -DPINS_MOD=keyer_pins \
        "$HERE/replay_tb.v" "$HERE/rx_dut.v" "$SRC/keyer_ser.v" "$SRC/keyer_pins.v"
    iverilog -g2005 -o "$OUT/replay_s0.vvp" -DS0 -DSER_MOD=keyer_s0_ser -DPINS_MOD=keyer_s0_pins \
        "$HERE/replay_tb.v" "$HERE/rx_dut.v" "$SRC/keyer_s0_ser.v" "$SRC/keyer_s0_pins.v"
fi
echo "built in $OUT: $(cd "$OUT" && ls rxsim_* replay_*.vvp 2>/dev/null | tr '\n' ' ')"
