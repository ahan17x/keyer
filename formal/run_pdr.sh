#!/bin/sh
# Runs the abc PDR tasks of one .sby file and prints one line per task:
#   PDR <file> <task> PASS | FAIL | UNKNOWN | ERROR
# Exit status 0 only if every task passes.  Usage: ./run_pdr.sh enoff.sby n2 n3 n8
#
# As in run_core_pdr.sh and run_ser.sh: sby's abc engine calls abc with a
# switch the GitHub runner's abc does not know (it prints its usage and sby
# reports no verdict), so sby only builds the AIGER model, with the Yosys it
# ships with (BUGS 44), and abc's pdr is run directly on it.
cd "$(dirname "$0")"
f=$1; shift
base=$(basename "$f" .sby)
status=0
for t in "$@"; do
  d="${base}_$t"
  rm -rf "$d"
  yowasp-sby --yosys yowasp-yosys -f "$f" "$t" >/dev/null 2>&1 || true
  if [ ! -s "$d/model/design_aiger.aig" ]; then
    echo "PDR $f $t ERROR"; echo "model build failed"; tail -5 "$d/logfile.txt" 2>/dev/null; status=1; continue
  fi
  res=$(yosys-abc -c "read_aiger $d/model/design_aiger.aig; fold; strash; pdr" 2>&1) || true
  if echo "$res" | grep -q "Property proved"; then echo "PDR $f $t PASS"
  elif echo "$res" | grep -q -E "was asserted|Property failed"; then echo "PDR $f $t FAIL"; echo "$res" | grep -E "asserted|failed" | head -3; status=1
  else echo "PDR $f $t UNKNOWN"; echo "$res" | tail -5; status=1
  fi
done
exit $status
