#!/bin/sh
# Review part 3b: the Verilator harness against Icarus on the same stimulus.
# For each case rxsim writes the per-cycle pad levels and its log; Icarus
# replays the levels into the same rx_dut.v and must write the same log.
# Usage: review/p3/b_clock_recovery/crosscheck.sh [OUT]   (after build.sh)
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-${OUT:-${TMPDIR:-/tmp}/keyer_p3b}}
iverilog -g2005 -o "$OUT/replay_frozen.vvp" -DSER_MOD=keyer_ser -DPINS_MOD=keyer_pins \
    "$HERE/tb/replay_tb.v" "$HERE/tb/rx_dut.v" "$OUT/frozen/keyer_ser.v" "$OUT/frozen/keyer_pins.v"
iverilog -g2005 -o "$OUT/replay_s0.vvp" -DS0 -DSER_MOD=keyer_s0_ser -DPINS_MOD=keyer_s0_pins \
    "$HERE/tb/replay_tb.v" "$HERE/tb/rx_dut.v" "$OUT/frozen/keyer_s0_ser.v" "$OUT/frozen/keyer_s0_pins.v"
if [ -f "$HERE/rtl/keyer_ser_cr.v" ]; then
    iverilog -g2005 -o "$OUT/replay_cr.vvp" -DSER_MOD=keyer_ser_cr -DPINS_MOD=keyer_pins \
        "$HERE/tb/replay_tb.v" "$HERE/tb/rx_dut.v" "$HERE/rtl/keyer_ser_cr.v" "$OUT/frozen/keyer_pins.v"
fi
n=0; bad=0
run() {  # variant, T, cfg(decimal), rxsim args...
    v=$1; T=$2; cfg=$3; shift 3
    [ -x "$OUT/rxsim_$v" ] || return 0
    n=$((n + 1))
    "$OUT/rxsim_$v" "$@" --dump "$OUT/x.stim" --log "$OUT/x.vl.log" > "$OUT/x.out"
    cyc=$(wc -l < "$OUT/x.stim" | tr -d ' ')
    vvp -n "$OUT/replay_$v.vvp" +stim="$OUT/x.stim" +log="$OUT/x.iv.log" +n="$cyc" +T="$T" +cfg="$cfg" > /dev/null
    if cmp -s "$OUT/x.vl.log" "$OUT/x.iv.log"; then
        echo "same  $v $* : $(cat "$OUT/x.out"), $(wc -l < "$OUT/x.vl.log" | tr -d ' ') log lines"
    else
        echo "DIFF  $v $*"; bad=$((bad + 1))
    fi
}
for v in frozen cr; do
    run $v 3 26 --mode eth --len 64 --frames 20 --seed 11
    run $v 3 26 --mode eth --len 64 --frames 20 --seed 12 --bin 9 --ppm 200
    run $v 3 26 --mode eth --len 64 --frames 20 --seed 13 --uni 14 --ppm -200
    run $v 3 26 --mode eth --len 1518 --frames 3 --seed 14 --dcd 12 --ppm 100
    run $v 40 53 --mode usb --kind data --len 8 --frames 20 --seed 15 --ppm 15000 --alt 60
    run $v 40 53 --mode usb --kind data --len 8 --ones --frames 20 --seed 16 --ppm -70000
    run $v 40 53 --mode usb --kind token --frames 20 --seed 17 --uni 150 --ppm -15000
done
run s0 40 53 --mode usb --kind data --len 8 --frames 20 --seed 15 --ppm 15000 --alt 60
run s0 40 53 --mode usb --kind data --len 8 --ones --frames 20 --seed 16 --ppm -70000
run s0 40 53 --mode usb --kind hs --frames 20 --seed 18 --bin 100
echo "$n cases, $bad differ"
[ "$bad" = 0 ]
