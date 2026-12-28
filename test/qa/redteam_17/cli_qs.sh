#!/bin/sh
# quickstart CLI under two Pythons; stdout, exit code, vcd hashes
W=test/qa/redteam_17
for PY in /usr/bin/python3 /opt/homebrew/bin/python3.13; do
  v=$($PY -c 'import sys;print("%d%d"%sys.version_info[:2])')
  for cmd in run flip; do
    d=$W/cli_$v_$cmd; d=$W/cli_${v}_$cmd; rm -rf $d; mkdir -p $d; cd $d
    nice -n 19 $PY -I -S $W/repo/tools/quickstart.py $cmd > stdout.txt 2> stderr.txt; echo "exit $?" > exit.txt
    nice -n 19 $PY -I -S $W/repo/tools/quickstart.py $cmd --json --vcd j.vcd > json.txt 2>>stderr.txt; echo "exit $?" >> exit.txt
  done
done
