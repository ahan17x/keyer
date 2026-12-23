#!/bin/bash
# Part 3a: the project's Verilator lint (scripts/check_all.sh at origin/s3a,
# steps "Verilator lint" and "Verilator lint, the hybrid") on
#   (1) the s3a tree as it is            -> UNOPTFLAT in keyer_crc.v (with -O0 on
#       Verilator 5.052; at the default level on CI's 5.020, run 51012175450)
#   (2) the s3a tree with review/p3/a_crc/rtl/keyer_crc.v in place of it
# Usage: bash review/p3/a_crc/lint.sh        (from the repository root)
# Reads sources with git archive; writes only under $T (a temp directory).
set -u
cd "$(dirname "$0")/../../.."
T=${T:-$(mktemp -d)}
rm -rf "$T/s3a" "$T/fix"; mkdir -p "$T/s3a" "$T/fix"
git archive origin/s3a src scripts/check_all.sh | tar -x -C "$T/s3a"
git archive origin/s3a src scripts/check_all.sh | tar -x -C "$T/fix"
cp review/p3/a_crc/rtl/keyer_crc.v "$T/fix/src/keyer_crc.v"
verilator --version
for tree in s3a fix; do
  cd "$T/$tree"
  # the RTL list is check_all.sh's own
  RTL=$(grep '^RTL=' scripts/check_all.sh | sed 's/^RTL="//; s/"$//')
  echo "== $tree: default build"
  verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Isrc $RTL --top-module tt_um_ahan17x_keyer
  echo "exit=$?"
  echo "== $tree: hybrid (NCORES=3 MEM512=1)"
  verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Isrc -GNCORES=3 -GMEM512=8\'h01 $RTL --top-module tt_um_ahan17x_keyer
  echo "exit=$?"
  # Verilator 5.052 (this Mac) breaks the cycle itself at its default
  # optimisation level and so does not warn on s3a; the check workflow's
  # 5.020 (Ubuntu 24.04 apt) does. -O0 turns 5.052's rewriting off, so the
  # ordering is per variable as written, which is what 5.020 judged.
  echo "== $tree: default build, -O0"
  verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -O0 -Isrc $RTL --top-module tt_um_ahan17x_keyer
  echo "exit=$?"
  echo "== $tree: hybrid, -O0"
  verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -O0 -Isrc -GNCORES=3 -GMEM512=8\'h01 $RTL --top-module tt_um_ahan17x_keyer
  echo "exit=$?"
  cd - >/dev/null
done
