#!/bin/sh
# does ast.parse("-"*N + "1") survive in Pyodide? prints N ok|exc|FATAL
W=test/qa/redteam_17
N=$1
printf 'import ast\ntry:\n    ast.parse("-"*%s+"1", mode="eval"); r="ok"\nexcept BaseException as e:\n    r=type(e).__name__\nr\n' $N > $W/probe_neg_$N.py
if nice -n 19 /opt/homebrew/bin/deno run -A $W/pyo.mjs $W/req_none.json $W/repo/site/playground $W/out_neg_$N.json $W/probe_neg_$N.py > $W/log_neg_$N.txt 2>&1; then
  echo "$N $(python3 -c "import json;print(json.load(open('$W/out_neg_$N.json'))['probe'])")"
else echo "$N FATAL $(grep -m1 'cause' -A1 $W/log_neg_$N.txt | tail -1)"; fi
