#!/bin/sh
# each typed request: Pyodide (own process) and the CLI under 3.9, 3.13, 3.14
W=test/qa/redteam_17
cd $W
for n in $(python3 -c "import json;print(' '.join(json.load(open('typed_names.json'))))"); do
  nice -n 19 /opt/homebrew/bin/deno run -A pyo.mjs req_t_$n.json repo/site/playground out_t_$n.json > log_t_$n.txt 2>&1 || echo "deno exit $?" >> log_t_$n.txt
  for P in /usr/bin/python3 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.14; do
    v=$($P -c 'import sys;print("%d%d"%sys.version_info[:2])')
    nice -n 19 python3 cli_sweep.py $P req_t_$n.json cli${v}_t_$n.json 2>/dev/null
  done
  echo done $n
done
