#!/bin/bash
# review/p3/a_crc/evidence_gds.sh
# What s3a's one evidence layout run (gds 51012175389, D-094 2) reported, read
# from its job log with the GitHub CLI (read-only; no artifact download), and
# the same lines of the frozen design's run 51012864700 from $RUN (already on
# disk). Reg-to-reg maximum frequency per corner after layout
# (OpenROAD.STAPostPNR's "Possible Clock Frequencies") and the placement
# utilisation the detailed placer printed last.
set -u
LOG=${LOG:-$(mktemp)}
[ -s "$LOG" ] || gh run view --job 157490962917 --log > "$LOG"
n=$(grep -n "Running 'OpenROAD.STAPostPNR'" "$LOG" | tail -1 | cut -d: -f1)
echo "s3a gds 51012175389 (job 157490962917), after STAPostPNR:"
tail -n +"$n" "$LOG" | grep -E '│ nom_(fast|slow|typ)[^│]*│ [0-9.]+ +│$' | head -3 | sed 's/^.*│ nom/  nom/'
echo "  last DPL utilisation: $(grep -o 'DPL-0009\] Utilization: [0-9.]*%' "$LOG" | tail -1)"
if [ -n "${RUN:-}" ]; then
  echo "frozen design, gds 51012864700:"
  grep -E 'nom_(fast|slow|typ)' "$RUN/58-openroad-stapostpnr/frequencies.rpt" | sed 's/^/  /'
  echo "  last DPL utilisation: $(grep -rho 'DPL-0009\] Utilization: [0-9.]*%' "$RUN"/*/*.log | tail -1)"
fi
echo "slack = 16.667 ns - 1000 / MHz"
