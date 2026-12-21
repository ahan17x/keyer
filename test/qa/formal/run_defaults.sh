#!/usr/bin/env bash
# Every task of defaults.sby but `control` must end FAIL (its cover
# unreachable); `control` must PASS (the setup reaches a real pin op).
set -u
cd "$(dirname "$0")"
SBY=${SBY:-yowasp-sby}
bad=0
for t in control pinop7 bcc_default; do
  want=FAIL; [ $t = control ] && want=PASS
  $SBY -f defaults.sby $t > /dev/null 2>&1
  st=$(cat defaults_$t/status 2>/dev/null | awk '{print $1}')
  echo "$t: $st (expected $want)"
  [ "$st" = "$want" ] || bad=1
  grep -h "Unreached cover\|Reached cover" defaults_$t/logfile.txt | head -3
done
exit $bad
