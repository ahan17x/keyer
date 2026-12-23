#!/bin/bash
# review/p3/e_top2/area.sh [MODULE...]
# Cells, flops and area of each core alone, frozen and with each sketch, with the
# commands of synth/core_only.ys (= synth/run_sram.ys's recipe) on the typ liberty.
# MODULE: keyer_core (tile 0) and keyer_s0_core (tiles 1, 2) by default.
# Writes $T/area_<module>_<variant>.stat and prints one line per run.
. "$(dirname "$0")/common.sh"
MODS=${*:-keyer_core keyer_s0_core}
for m in $MODS; do
  for v in frozen A B AB; do
    d=$(vdir $v); o="$T/area_${m}_$v"
    cat > "$o.ys" <<YS
read_verilog -I$d $d/$m.v
hierarchy -check -top $m
proc; flatten; opt -full; memory -nomap; opt; memory_map; opt -full
techmap; opt -fast
dfflibmap -liberty $LIB
abc -liberty $LIB
opt_clean
tee -o $o.stat stat -liberty $LIB
YS
    heavy "$YOSYS" -q -l "$o.log" "$o.ys" >/dev/null 2>&1 || { echo "yosys failed: $m $v"; tail -5 "$o.log"; exit 1; }
    python3 "$HERE/statline.py" "$o.stat" "$m" "$v"
  done
done
