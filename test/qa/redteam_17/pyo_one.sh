#!/bin/sh
# run one Python snippet (last expression = result) after the page's boot, under Pyodide. usage: pyo_one.sh TAG SNIPPET_FILE
W=test/qa/redteam_17
if nice -n 19 /opt/homebrew/bin/deno run -A $W/pyo.mjs $W/req_none.json $W/repo/site/playground $W/out_$1.json $2 > $W/log_$1.txt 2>&1; then
  echo "$1 $(python3 -c "import json;print(json.load(open('$W/out_$1.json'))['probe'])")"
else echo "$1 FATAL $(grep -m1 'cause' -A1 $W/log_$1.txt | tail -1)"; fi
