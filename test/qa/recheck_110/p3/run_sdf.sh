#!/bin/bash
# run_sdf.sh SDF_DELAYS.PY NETLIST CELLS SLOW.sdf WORK MACROS...: the undamaged file, then each plant, slow corner
P=$(cd "$(dirname "$0")" && pwd); D=$1; NL=$2; C=$3; S=$4; W=$5; shift 5
M=("$@")
one() { echo "== $1"; nice -n 10 python3 "$D" "$NL" "$2" "$W/out.v" --pick max --merge max --cells "$C" "${M[@]}" > "$W/o.txt" 2>&1; r=$?; cat "$W/o.txt"; echo "exit $r"; }
one undamaged "$S"
for c in n1 n2 n3 n4 n5 n6 n7 n8; do python3 "$P/plant_sdf.py" "$S" "$W" $c; one $c "$W/$c.sdf"; rm -f "$W/$c.sdf" "$W/out.v"; done
