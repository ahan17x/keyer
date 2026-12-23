#!/bin/bash
# review/p3/e_top2/timing.sh [TOP...]
# Pre-layout timing of a whole tile, frozen and with each sketch core, on the typ and the
# slow liberty. TOP: keyer_tile (tile 0, default) and/or keyer_s0_tile (tiles 1, 2).
# Recipe: synth/run_sram.ys's commands (SRAM macro black-boxed, flattened), with ABC's
# mapping followed by the finishing steps of the layout flow's own script, as
# review/p1/timing.sh does (run 51012864700, 06-yosys-synthesis/DELAY_4.abc: `buffer -c
# -N 10; topo; stime -c; upsize -c; dnsize -c; stime -p`, driving cell buf_4, load 6 fF).
# Then sta.py gives the longest path to every end point, once from any start point
# and once from the instruction word (the SRAM's A_DOUT, where every one of the layout
# run's 1000 worst setup paths starts).
# No wires, no clock tree, no clock-to-Q or setup, no repair buffers: logic only.
# MAP=layout (needs RUN): the mapping script is the layout run's DELAY_4.abc itself,
# which maps for delay as the layout's synthesis did; the default, area-oriented
# mapping moves the longest path by several per cent between two netlists that differ
# in a few gates (review/p1/timing.sh found the same), so compare versions with
# MAP=layout. Its files carry the suffix _lm.
# Writes $T/time_<top>_<variant>_<corner>[_lm].{log,json,all,ir,gstat} and prints the
# worst path of each (ABC's and sta.py's, which agree within 2 %) and the mapped area.
. "$(dirname "$0")/common.sh"
TOPS=${*:-keyer_tile}
SUF=""
ABC='strash; &get -n; &fraig -x; &put; scorr; dc2; dretime; strash; &get -n; &dch -f; &nf; &put; buffer -c -N 10; topo; stime -c; upsize -c; dnsize -c; stime -p'
if [ "${MAP:-}" = layout ]; then
  ABC=$(grep -v print_stats "${RUN:?set RUN}/GDS_logs/runs/wokwi/06-yosys-synthesis/DELAY_4.abc" | tr '\n' ';'); SUF=_lm
fi
for top in $TOPS; do
  pre=keyer_; [ $top = keyer_s0_tile ] && pre=keyer_s0_
  for v in frozen A B AB; do
    d=$(vdir $v); files=""
    for f in fifo imem pins core host capture ser tile; do files="$files $d/$pre$f.v"; done
    for corner in typ slow; do
      L=$LIB; [ $corner = slow ] && L=$LIBSLOW
      o="$T/time_${top}_${v}_$corner$SUF"
      echo "$ABC" > "$o.abc"; printf 'set_driving_cell sg13cmos5l_buf_4\nset_load 6.0\n' > "$o.sdc"
      cat > "$o.ys" <<YS
read_verilog -lib $d/RM_IHPSG13_1P_512x16_c2_bm_bist.v
read_verilog -lib $d/RM_IHPSG13_1P_256x16_c2_bm_bist.v
read_verilog -I$d $files
hierarchy -check -top $top
proc; flatten; opt -full; memory -nomap; opt; memory_map; opt -full
techmap; opt -fast
tee -q -o $o.gstat stat
dfflibmap -liberty $L
abc -liberty $L -constr $o.sdc -script $o.abc
opt_clean
write_json $o.json
YS
      heavy "$YOSYS" -q -l "$o.log" "$o.ys" >/dev/null 2>&1 || { echo "yosys failed: $top $v $corner"; tail -5 "$o.log"; exit 1; }
      python3 "$HERE/sta.py" "$o.json" "$L" > "$o.all"
      python3 "$HERE/sta.py" "$o.json" "$L" --from 'u_sram/A_DOUT' > "$o.ir"
      abc_ps=$(grep -oE 'Delay = *[0-9.]+ ps' "$o.log" | tail -1 | grep -oE '[0-9.]+')
      gen=$(grep -E '^ +[0-9]+ +cells$|Number of cells' "$o.gstat" | tail -1 | grep -oE '[0-9]+' | head -1)
      area=$(python3 "$HERE/sta.py" "$o.json" "$L" --area 1)
      echo "$top $v $corner$SUF: $area; ABC stime -p ${abc_ps} ps; sta.py $(tail -1 "$o.all"); from the instruction word $(tail -1 "$o.ir" | sed 's/worst end point: //'); gates before mapping $gen"
    done
  done
done
