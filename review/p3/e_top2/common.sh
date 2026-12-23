# review/p3/e_top2/common.sh: shared by the scripts of candidate 3e (source it).
#   LIB   liberty (typ) of the IHP CMOS5L standard cells; required
#   T     scratch directory (default: a mktemp directory removed on exit)
#   LOCK  directory used as a mutex around heavy jobs (default: none)
#   REF   the frozen chip (default keyer-s5)
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
REF=${REF:-keyer-s5}
: "${LIB:?set LIB to sg13cmos5l_stdcell_typ_1p20V_25C.lib}"
LIBSLOW=${LIBSLOW:-$(dirname "$LIB")/sg13cmos5l_stdcell_slow_1p08V_125C.lib}
if [ -z "${T:-}" ]; then T=$(mktemp -d "${TMPDIR:-/tmp}/p3e.XXXXXX"); trap 'rm -rf "$T"' EXIT; fi
mkdir -p "$T"
YOSYS=${YOSYS:-yosys}

# vdir VARIANT -> a directory holding the frozen src/ (git archive of $REF), with the
# sketch of that variant (rtl/VARIANT/*.v, *.vh) laid over it; VARIANT frozen = no overlay
vdir() {
  local d="$T/src_$1"
  if [ ! -d "$d" ]; then
    mkdir -p "$d.tmp" && git -C "$ROOT" archive "$REF" src | tar -x -C "$d.tmp" && mv "$d.tmp/src" "$d" && rmdir "$d.tmp"
    [ "$1" = frozen ] || cp "$HERE/rtl/$1"/*.v "$HERE/rtl/$1"/*.vh "$d"/
  fi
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
