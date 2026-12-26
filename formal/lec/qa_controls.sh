#!/bin/bash
# QA's wrong designs (red team 14, plant_qa.py; red team 19, plant_qa2.py)
# through run.sh:
# every one must be refused, exit 1, with its class in a "REJECTED (<class>)"
# line, by the structural checks (run.sh with LEC_STRUCTURE_ONLY=1 stops
# with exit 3 after them, so a case they miss fails here in minutes rather
# than after the full proof).
#
#   formal/lec/qa_controls.sh NETLIST RTLROOT OUTDIR [STDCELL_V UDP_V]
#
# NETLIST   a gds run's tt_submission/tt_um_ahan17x_keyer.v (pdk.json beside it)
# RTLROOT   the checkout it was built from (info.yaml, src/); not modified
# OUTDIR    one folder per case: the planted files and run.sh's output
# STDCELL_V, UDP_V  the PDK models, as for run.sh (fetched if not given)
# Prints one line per case and exits 0 if every case was refused as
# expected, 1 if any was accepted or refused for another reason, 2 on a
# setup error.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
if [ $# -ne 3 ] && [ $# -ne 5 ]; then sed -n '2,16p' "$0"; exit 2; fi
NETLIST=$1; ROOT=$2; OUT=$3; shift 3
mkdir -p "$OUT" || exit 2
OUT=$(cd "$OUT" && pwd)
bad=0
n=0
for plant in plant_qa.py plant_qa2.py; do
for c in $(python3 -I "$HERE/$plant" --ids | tr -d '[]",'); do
  n=$((n + 1))
  d=$OUT/$c
  python3 -I "$HERE/$plant" --apply "$c" "$NETLIST" "$ROOT" "$d" > "$d.plant.txt" ||
    { echo "qa_controls: cannot plant $c"; exit 2; }
  reason=$(python3 -I "$HERE/$plant" --reason "$c")
  # rtl_cwdinc: started from a folder with a stale include file
  cwd=$PWD; [ -d "$d/cwd" ] && cwd=$d/cwd
  (cd "$cwd" && LEC_STRUCTURE_ONLY=1 LEC_RTL_ROOT=$d/rtl bash "$HERE/run.sh" "$d/netlist.v" "$@") > "$d/lec.txt" 2>&1
  rc=$?
  if [ $rc -eq 1 ] && grep -q -F "REJECTED ($reason)" "$d/lec.txt"; then
    echo "$c: refused as expected ($reason): $(grep -m1 -F "REJECTED ($reason)" "$d/lec.txt" | cut -c1-200)"
  else
    echo "$c: NOT as expected: run.sh exit $rc, wanted exit 1 with REJECTED ($reason); planted: $(cat "$d.plant.txt")"
    grep -v '^  ' "$d/lec.txt" | tail -15 | sed 's/^/    /'
    bad=1
  fi
  rm -rf "$d/rtl" "$d/netlist.v"      # about 15 MB a case
done
done
[ $bad -eq 0 ] && echo "qa_controls: all $n refused"
exit $bad
