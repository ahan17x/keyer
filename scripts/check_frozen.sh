#!/usr/bin/env bash
# DECISIONS D-062: the frozen modules of Keyer-N are byte-identical to the
# rtl-freeze tag, and src/keyer_tile.v is the frozen top with only its
# module name changed. Prints every difference and exits 1 on any.
set -u
cd "$(dirname "$0")/.."
tag=rtl-freeze
git rev-parse -q --verify "refs/tags/$tag" >/dev/null || git fetch -q --depth=1 origin "refs/tags/$tag:refs/tags/$tag" 2>/dev/null
git rev-parse -q --verify "refs/tags/$tag" >/dev/null || { echo "check_frozen: tag $tag not found (git fetch --tags)"; exit 1; }
bad=0
for f in keyer_core.v keyer_pins.v keyer_fifo.v keyer_imem.v keyer_capture.v keyer_ser.v keyer_host.v keyer_isa.vh RM_IHPSG13_1P_256x16_c2_bm_bist.v; do
  if git show "$tag:src/$f" | cmp -s - "src/$f"; then
    echo "frozen  src/$f  $(shasum -a 256 "src/$f" | cut -c1-16)"
  else
    echo "CHANGED src/$f against $tag"; git show "$tag:src/$f" | diff - "src/$f" | head -20; bad=1
  fi
done
if git show "$tag:src/tt_um_ahan17x_keyer.v" \
   | sed 's/^module tt_um_ahan17x_keyer /module keyer_tile /' | cmp -s - src/keyer_tile.v; then
  echo "frozen  src/keyer_tile.v = $tag src/tt_um_ahan17x_keyer.v with the module renamed"
else
  echo "CHANGED src/keyer_tile.v is not the frozen top with only the module renamed"
  git show "$tag:src/tt_um_ahan17x_keyer.v" | sed 's/^module tt_um_ahan17x_keyer /module keyer_tile /' | diff - src/keyer_tile.v | head -20
  bad=1
fi
[ $bad -eq 0 ] && echo "check_frozen: all frozen files match $tag" || echo "check_frozen: FAILED"
exit $bad
