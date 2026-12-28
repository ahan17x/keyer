#!/usr/bin/env bash
# Every task of defaults.sby but the controls must end FAIL (its cover
# unreachable); `control` and `s0_control` must PASS (a real pin op).
set -u
cd "$(dirname "$0")"
SBY=${SBY:-yowasp-sby}
bad=0
for t in control pinop7 bcc_default xfer_default maj_default s0_control s0_pinop7 s0_bcc_default s0_xfer_default s0_maj_default; do
  want=FAIL; case $t in control|s0_control) want=PASS;; esac
  $SBY -f defaults.sby $t > /dev/null 2>&1
  st=$(cat defaults_$t/status 2>/dev/null | awk '{print $1}')
  echo "$t: $st (expected $want)"
  [ "$st" = "$want" ] || bad=1
  grep -h "Unreached cover\|Reached cover" defaults_$t/logfile.txt | head -3
done
exit $bad
