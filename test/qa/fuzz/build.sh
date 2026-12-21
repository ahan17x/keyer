#!/usr/bin/env bash
# Build the QA fuzz harness: the RTL top with the chip's parameters
# (NCORES=3, MEM512=1: the hybrid, SEMANTICS 19, src/config.json) and the
# vendored behavioural SRAM models, as test/Makefile compiles them.
# Usage: test/qa/fuzz/build.sh [OUTDIR] [extra verilator args]
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
OUT=${1:-$HERE/obj}
shift || true
SRCS=$(sed -En 's/^PROJECT_SOURCES *[+]?= *//p' "$ROOT/test/Makefile" | tr '\n' ' ')
FILES=()
for s in $SRCS; do FILES+=("$ROOT/src/$s"); done
M=$ROOT/macro
FILES+=("$M/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v"
        "$M/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_512x16_c2_bm_bist.v"
        "$M/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_256x16_c2_bm_bist.v")
NCORES=${KEYER_NCORES:-3}
MEM512=${KEYER_MEM512:-1}
verilator --cc --exe --build -O3 -j 0 -Wno-fatal -Wno-lint -Wno-style -Wno-TIMESCALEMOD \
  --no-timing --x-assign 0 --x-initial unique \
  -DFUNCTIONAL -I"$ROOT/src" --top-module tt_um_ahan17x_keyer \
  -GNCORES=$NCORES -GMEM512=$MEM512 \
  --Mdir "$OUT" -o harness "$@" "${FILES[@]}" "$HERE/harness.cpp" > "$OUT.log" 2>&1 || { tail -30 "$OUT.log"; exit 1; }
echo "$OUT/harness"
