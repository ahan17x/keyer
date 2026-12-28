#!/bin/sh
# RT16: reproduce every LATENCY.md number with lat_tb.v (no project harness).
# Phase sweep: every 7 ps from 1 ps, plus T - 1 ps, both parities of the edge
# cycle e, rising and falling edges.
set -e
W=$(cd "$(dirname "$0")" && pwd); cd $W
./build.sh
V="nice -n 19 vvp -n lat_tb.vvp"
mkdir -p out
sweep () {  # name args...
    n=$1; shift
    $V "$@" +STEP=7 +PHI0=1 > out/$n.txt
    $V "$@" +STEP=100000 +PHI0=16666 | grep '^R' >> out/$n.txt
}
sweep pass_x0   +MODE=0 +SRC=15 +DST=0 +XOR=0
sweep pass_x1   +MODE=0 +SRC=15 +DST=0 +XOR=1 +FLIP=flip.hex
sweep answer_t0 +MODE=1 +THREAD=0
sweep answer_t1 +MODE=1 +THREAD=1
# other tiles answering (256-word tiles 1 and 2), coarse
for tile in 1 2; do for th in 0 1; do
    $V +MODE=1 +THREAD=$th +TILE=$tile +STEP=211 > out/answer_tile${tile}_t$th.txt
done; done
# clock 16666 ps (8333/8333), coarse
$V +MODE=0 +XOR=0 +STEP=211 +TLO=8333 +THI=8333 > out/pass_x0_T16666.txt
$V +MODE=1 +THREAD=0 +STEP=211 +TLO=8333 +THI=8333 > out/answer_t0_T16666.txt
# every source pin 0-15 to every output pin, flip off and on, coarse
for dst in 0 1 2 3 4 5 6 7 18 19 20 21 22 23; do
  if [ $dst = 0 ]; then f=flip.hex; else f=flip_$dst.hex; fi
  for src in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    [ $src = $dst ] && continue
    for x in 0 1; do
      $V +MODE=0 +SRC=$src +DST=$dst +XOR=$x +FLIP=$f +STEP=2777 +GAP=6 > out/pins_s${src}_d${dst}_x$x.txt
    done
  done
done
# pulse widths: is every edge answered?
$V +MODE=2 +THREAD=0 +PHI0=5000 > out/pulses_t0.txt
$V +MODE=2 +THREAD=1 +PHI0=5000 > out/pulses_t1.txt
python3 analyze.py
