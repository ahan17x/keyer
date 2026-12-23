# review/p1/common.sh: shared by every script in review/p1 (source it).
#   LIB   liberty (typ) of the IHP CMOS5L standard cells; required
#   RUN   directory holding the layout run 51012864700 (scripts that read reports)
#   P1TMP scratch directory (default: a mktemp directory removed on exit)
#   LOCK  directory used as a mutex around heavy jobs (default: none)
set -u
P1=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$P1/../.." && pwd)
REF=${REF:-keyer-s5}
: "${LIB:?set LIB to sg13cmos5l_stdcell_typ_1p20V_25C.lib}"
LIBSLOW=${LIBSLOW:-$(dirname "$LIB")/sg13cmos5l_stdcell_slow_1p08V_125C.lib}
if [ -z "${P1TMP:-}" ]; then P1TMP=$(mktemp -d "${TMPDIR:-/tmp}/p1.XXXXXX"); trap 'rm -rf "$P1TMP"' EXIT; fi
mkdir -p "$P1TMP"
YOSYS=${YOSYS:-yosys}

# frozen sources -> $P1TMP/frozen/src (git archive, so any checkout gives the same files)
frozen() {
  if [ ! -d "$P1TMP/frozen/src" ]; then
    mkdir -p "$P1TMP/frozen" && git -C "$ROOT" archive "$REF" src | tar -x -C "$P1TMP/frozen"
  fi
  echo "$P1TMP/frozen/src"
}

# a copy of the frozen src with the files of one idea directory laid over it
overlay() {   # overlay IDEA_DIR -> prints the directory
  local idea=$1 d="$P1TMP/ov_$(basename "$1")"
  rm -rf "$d"; mkdir -p "$d"; cp "$(frozen)"/* "$d"/; cp "$idea"/*.v "$idea"/*.vh "$d"/ 2>/dev/null
  echo "$d"
}

# run a heavy command under the shared lock (one yosys job at a time on the Mac)
heavy() {
  if [ -n "${LOCK:-}" ]; then
    until mkdir "$LOCK" 2>/dev/null; do sleep 5; done
    "$@"; local rc=$?
    rmdir "$LOCK"
    return $rc
  else "$@"; fi
}

# the chip's file list (info.yaml at keyer-s5), tile 0 = keyer_tile, tiles 1,2 = keyer_s0_tile
CHIP_FILES="keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v keyer_s0_fifo.v keyer_s0_imem.v keyer_s0_pins.v keyer_s0_core.v keyer_s0_host.v keyer_s0_capture.v keyer_s0_ser.v keyer_s0_tile.v keyer_front.v keyer_xbar.v tt_um_ahan17x_keyer.v"
