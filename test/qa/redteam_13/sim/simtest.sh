#!/bin/bash
# rt13: run the simulation test on the frozen RTL and on mutants, both tile kinds.
#   bash simtest.sh TEST_PIN pin.hex frozen t_pin_pipe
#   bash simtest.sh TEST_PUSH push.hex frozen t_outbox_flip
cd "$(dirname "$0")"
T=$1; H=$2; shift 2
PY=${PY:-python3}
for m in "$@"; do for k in keyer_ keyer_s0_; do
    d=build/$m.$k; rm -rf $d; $PY gen.py $m $k $d
    def="-DKEYER_IMEM_FLOPS -DKEYER_S0_IMEM_FLOPS"; [ $k = keyer_s0_ ] && def="$def -DS0"
    iverilog -g2005 $def -D$T -DPROG=\"$H\" -I$d -o $d/sim tb.v $d/${k}*.v 2>&1 | grep -v 'warning' | head -5
    printf "%-10s %-15s %-10s " $T $m ${k%_}; vvp -n $d/sim | grep -E 'PASS|FAIL|cycle' | head -4 | tr '\n' ' '; echo
done; done
