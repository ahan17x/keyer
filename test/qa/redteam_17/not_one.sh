#!/bin/sh
# the page's request path with st7735's program plus ".equ ZZ, not not ... 1" (N times): ok|error|FATAL
W=test/qa/redteam_17
N=$1
python3 - $N <<'PY'
import json, sys
n = int(sys.argv[1]); W = "test/qa/redteam_17"
cat = {e["id"]: e for e in json.load(open(W + "/repo/site/playground/catalogue.json"))}
a = "        .equ SCK_HZ, 1000000\n"
src = cat["st7735"]["source"].replace(a, a + "        .equ ZZ, " + "not " * n + "1\n", 1)
json.dump([dict(id="st7735", flip=False, source=src, text=None, bit="stop")], open(W + "/req_not_%d.json" % n, "w"))
PY
nice -n 19 /opt/homebrew/bin/deno run -A $W/pyo.mjs $W/req_not_$N.json $W/repo/site/playground $W/out_not_$N.json > $W/log_not_$N.txt 2>&1
if grep -q "fatal error" $W/log_not_$N.txt; then echo "$N FATAL"; else echo "$N $(python3 -c "import json;r=json.load(open('$W/out_not_$N.json'))['results'][0];print(r.get('error','ok')[:60])")"; fi
