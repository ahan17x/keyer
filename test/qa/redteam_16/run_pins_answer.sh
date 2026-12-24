#!/bin/sh
# RT16: the answer path (WTR p / SET 21 / WTF p / CLR 21 / BRA) for every
# input pin p = 0..15, threads 0 and 1, coarse phase sweep.
set -e
W=$(cd "$(dirname "$0")" && pwd); cd $W
./build.sh
for p in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do for th in 0 1; do
  nice -n 19 vvp -n lat_tb.vvp +MODE=1 +SRC=$p +PROG=answer_p$p.hex +THREAD=$th +STEP=1111 > out/apin_p${p}_t$th.txt
done; done
python3 - <<'PY'
import glob, os, sys
sys.path.insert(0, '.')
from analyze import summarise
bad = 0
for f in sorted(glob.glob('out/apin_*.txt')):
    s = summarise(os.path.basename(f))
    bad += s['mism'] + len(s['bad'])
    print(os.path.basename(f), s['n'], s['hist'], 'mismatches', s['mism'], 'BAD', len(s['bad']))
print('total mismatches+BAD', bad)
PY
