#!/bin/bash
# Formal equivalence of a hardened gate-level netlist and the RTL in src/
# (DECISIONS D-104 1), with Yosys. formal/lec/README.md explains the method.
#
#   formal/lec/run.sh NETLIST [STDCELL_V UDP_V]
#
# NETLIST   the netlist of a gds run's tt_submission artifact
#           (tt_submission/tt_um_ahan17x_keyer.v).
# STDCELL_V, UDP_V  the PDK's sg13cmos5l_stdcell.v and sg13cmos5l_udp.v.
#           Without them the script fetches both from IHP-Open-PDK at the
#           commit pdk.json (beside NETLIST) names (docs/FACTS.md I11).
#
# Gold is src/ read as LibreLane reads it (the info.yaml source files,
# SYNTH_PARAMETERS from src/config.json, `SYNTHESIS defined by Yosys); gate
# is the netlist with the cell models formal/lec/cells.py makes. The SRAM
# macros are black boxes on both sides. Steps:
#   0. rtl_check.py refuses RTL the proof cannot speak for: simulation-only
#      or synthesis-only code, level-sensitive event lists, hot comments,
#      unmodelled config.json keys and macros, initial values, resolved or
#      floating nets, a source list or include it would read differently
#   1. netlist_form.py refuses a netlist that is not just PDK cells and
#      SRAMs joined by one-bit wires; cells.py models (refusing a netlist that defines its own modules)
#      and their Icarus check against the PDK's (check_cells.py)
#   2. Yosys flattens both sides to single-bit gates and flops (gold also
#      gets Yosys's FSM recoding and memory mapping, as synthesis did);
#      the netlist file must define only the top, and Yosys's `check` must
#      find no net with two drivers, no used net without one, no loop;
#      2b proves that FSM recoding on the RTL (equiv_induct, -encfile)
#   3. lec.py pairs every flop and cuts both sides at flops and macros
#      (and checks the drivers again)
#   4. Yosys proves every cut point equal (equiv_make, equiv_simple -undef,
#      equiv_status -assert)
# Prints the counts and EQUIVALENT, or what differs; a design a structural
# check refuses prints "REJECTED (<class>): ..." lines. Exit 0 if
# equivalent, 1 on a refusal, any difference or unpaired flop, 2 on a tool
# or setup error.
# LEC_WORK=DIR keeps the work files there (default: a temporary directory,
# deleted). LEC_RTL_ROOT=DIR reads src/ and info.yaml from another checkout
# (the workflow checks the netlist against the commit it was built from).
# LEC_STRUCTURE_ONLY=1 stops after step 2's structural checks with exit 3
# if they pass (formal/lec/qa_controls.sh: its designs must be refused there).
# Needs bash, python3, yosys (or yowasp-yosys), iverilog, curl.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "${LEC_RTL_ROOT:-$HERE/../..}" && pwd) || exit 2
SRC=$ROOT/src
TOP=tt_um_ahan17x_keyer
if [ $# -ne 1 ] && [ $# -ne 3 ]; then
  sed -n '2,12p' "$0"; exit 2
fi
NETLIST=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
[ -f "$NETLIST" ] || { echo "lec: no netlist $1"; exit 2; }
if command -v yosys >/dev/null 2>&1; then YOSYS=yosys
elif command -v yowasp-yosys >/dev/null 2>&1; then YOSYS=yowasp-yosys
else echo "lec: no yosys or yowasp-yosys on PATH"; exit 2
fi
if [ -n "${LEC_WORK:-}" ]; then W=$LEC_WORK; mkdir -p "$W"
# yowasp-yosys (WebAssembly) reaches only the current directory, not /tmp
elif [ "$YOSYS" = yowasp-yosys ]; then W=$(mktemp -d "$PWD/.lec.XXXXXX") || exit 2; trap 'rm -rf "$W"' EXIT
else W=$(mktemp -d "${TMPDIR:-/tmp}/lec.XXXXXX") || exit 2; trap 'rm -rf "$W"' EXIT
fi
T0=$(date +%s)
peak=0

# 0. the RTL: nothing the synthesis reading leaves out or reads differently
python3 -I "$HERE/rtl_check.py" "$ROOT"
rc=$?
if [ $rc -eq 1 ]; then echo "NOT EQUIVALENT (the RTL is refused, above)"; exit 1; fi
[ $rc -eq 0 ] || exit 2
# Yosys looks for an `include in the current folder before src/ (QA red
# team 19, rtl_cwdinc): a copy there must be src/'s own
for f in $(grep -hoE '`include +"[^"]+"' "$SRC"/*.v "$SRC"/*.vh | sed 's/.*"\(.*\)"/\1/' | sort -u); do
  if [ -e "$f" ] && [ -e "$SRC/$f" ] && ! cmp -s "$f" "$SRC/$f"; then
    echo "REJECTED (include path): $PWD/$f differs from src/$f, and Yosys would read it instead"
    echo "NOT EQUIVALENT (start the check from another folder)"; exit 1
  fi
done

# run CMD...: runs it, recording peak resident memory (macOS and GNU time;
# without /usr/bin/time it just runs it)
run() {
  local log=$W/time.$$
  if [ ! -x /usr/bin/time ]; then "$@"; return $?
  elif /usr/bin/time -l true >/dev/null 2>&1; then
    /usr/bin/time -l "$@" 2>"$log.err"; local rc=$?
    local kb=$(( $(awk '/maximum resident set size/{print $1}' "$log.err" | tail -1) / 1024 ))
    grep -v -E '^ +[0-9]+ +[a-z]|real|^$' "$log.err" >&2
  else
    /usr/bin/time -v "$@" 2>"$log.err"; local rc=$?
    local kb=$(awk -F: '/Maximum resident set size/{gsub(/ /,"",$2); print $2}' "$log.err" | tail -1)
    grep -v -E '^\s+[A-Z].*: ' "$log.err" | grep -v 'Command being timed' >&2
  fi
  [ "${kb:-0}" -gt "$peak" ] && peak=$kb
  return $rc
}

# 0. PDK cell models
if [ $# -eq 3 ]; then STDCELL=$2; UDP=$3
else
  PDKJ=$(dirname "$NETLIST")/pdk.json
  [ -f "$PDKJ" ] || { echo "lec: no $PDKJ to name the PDK commit; give STDCELL_V UDP_V"; exit 2; }
  REV=$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["PDK_VERSION"]) if d["PDK"]=="ihp-sg13cmos5l" else sys.exit("PDK " + d["PDK"])' "$PDKJ") || exit 2
  mkdir -p "$W/pdk"
  for f in sg13cmos5l_stdcell.v sg13cmos5l_udp.v; do
    curl -sSfL --retry 3 -o "$W/pdk/$f" \
      "https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/$REV/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/$f" ||
      { echo "lec: cannot fetch $f at $REV"; exit 2; }
  done
  STDCELL=$W/pdk/sg13cmos5l_stdcell.v; UDP=$W/pdk/sg13cmos5l_udp.v
  echo "PDK models: IHP-Open-PDK $REV"
fi
echo "netlist: $NETLIST ($(shasum -a 256 "$NETLIST" 2>/dev/null | cut -c1-16 || sha256sum "$NETLIST" | cut -c1-16))"

# 1. cell models, checked against the PDK's in Icarus
python3 -I "$HERE/cells.py" "$STDCELL" "$NETLIST" > "$W/cells_lec.v"
rc=$?
if [ $rc -eq 1 ]; then echo "NOT EQUIVALENT (the netlist is refused, above)"; exit 1; fi
[ $rc -eq 0 ] || exit 2
python3 -I "$HERE/netlist_form.py" "$NETLIST" "$STDCELL" \
  "$SRC/RM_IHPSG13_1P_512x16_c2_bm_bist.v" "$SRC/RM_IHPSG13_1P_256x16_c2_bm_bist.v"
rc=$?
if [ $rc -eq 1 ]; then echo "NOT EQUIVALENT (the netlist is refused, above)"; exit 1; fi
[ $rc -eq 0 ] || exit 2
python3 -I "$HERE/check_cells.py" "$STDCELL" "$UDP" "$NETLIST" "$W/cells" > "$W/check_cells.txt"
rc=$?
tail -1 "$W/check_cells.txt"
if [ $rc -ne 0 ]; then cat "$W/check_cells.txt"; exit $rc; fi

# 2. both sides to flat single-bit logic
FILES=$(python3 -I "$HERE/rtl_check.py" --files "$ROOT") || exit 2
CHPARAM=$(python3 -I -c '
import json, sys
p = json.load(open(sys.argv[1])).get("SYNTH_PARAMETERS", [])
print(" ".join("-set %s %s" % tuple(x.split("=", 1)) for x in p))' "$SRC/config.json") || exit 2
MACROS="$SRC/RM_IHPSG13_1P_512x16_c2_bm_bist.v $SRC/RM_IHPSG13_1P_256x16_c2_bm_bist.v"
echo "gold: src/ ($(echo $FILES | wc -w | tr -d ' ') files), chparam $CHPARAM"
{
  echo "read_verilog -I$SRC $(for f in $FILES; do printf '%s ' "$SRC/$f"; done)"
  echo "read_verilog -lib $MACROS"
  [ -n "$CHPARAM" ] && echo "chparam $CHPARAM $TOP"
  cat <<EOF
hierarchy -check -top $TOP
proc
flatten -noscopeinfo
opt_expr
opt_clean
EOF
} > "$W/gold_read.ys"
{
  cat "$W/gold_read.ys"
  cat <<EOF
tee -o $W/gold_check1.txt check
fsm -encfile $W/gold_fsm.enc
opt_clean
memory -nomap
memory_map
opt_expr
opt_clean
dffunmap
techmap
opt_clean
tee -o $W/gold_check2.txt check
tee -o $W/gold_stat.txt stat
write_json $W/gold.json
EOF
} > "$W/gold.ys"
# the netlist is read first and alone: it must define only the top
cat > "$W/gate.ys" <<EOF
read_verilog $NETLIST
tee -o $W/netlist_modules.txt ls
read_verilog $W/cells_lec.v
read_verilog -lib $MACROS
hierarchy -check -top $TOP
proc
flatten -noscopeinfo
tee -o $W/gate_check1.txt check
opt_clean
techmap
opt_clean
tee -o $W/gate_check2.txt check
tee -o $W/gate_stat.txt stat
write_json $W/gate.json
EOF
# netlist_modules: the modules the netlist file defines (Yosys's `ls` right
# after reading it alone) must be the top only: a model of its own would
# replace the PDK's (QA red team 14, qa_own_model)
netlist_modules() {
  [ -f "$W/netlist_modules.txt" ] || return 0
  local own
  own=$(awk '/modules:/{m=1; next} m && NF==1 {print $1}' "$W/netlist_modules.txt" |
        sed 's/^\\//' | grep -v -x "$TOP" | tr '\n' ' ')
  if [ -n "$own" ]; then
    echo "REJECTED (netlist defines a module): the netlist file defines ${own}(as Yosys reads it); it must hold only $TOP"
    echo "NOT EQUIVALENT (the netlist is refused, above)"; exit 1
  fi
}
# structure SIDE: Yosys's check on the flattened design (before and after
# techmap) must report nothing. A net with two drivers (a short) or a used
# net without one would pass the proof, which keeps one driver per bit and
# reads an undriven bit as x, a don't care (QA red team 14).
structure() {
  local side=$1 f n at bad=0
  for f in "$W/${side}_check1.txt" "$W/${side}_check2.txt"; do
    case $f in *1.txt) at="flattened";; *) at="after techmap";; esac
    n=$(grep -oE "Found and reported [0-9]+ problems" "$f" | grep -oE "[0-9]+")
    [ -n "$n" ] || { echo "lec: no check result in $f"; exit 2; }
    [ "$n" -eq 0 ] && continue
    bad=1
    grep -q "multiple conflicting drivers" "$f" && echo "REJECTED (multiply driven net): $side, Yosys check ($at):"
    grep -q "is used but has no driver" "$f" && echo "REJECTED (undriven net): $side, Yosys check ($at):"
    grep "^Warning" "$f" | grep -q -v -E "multiple conflicting drivers|is used but has no driver" &&
      echo "REJECTED (Yosys check): $side ($at):"
    grep -E "^Warning|^ +port " "$f" | head -20 | sed 's/^/  /'
  done
  if [ $bad -ne 0 ]; then echo "NOT EQUIVALENT (the $side side is refused, above)"; exit 1; fi
}
for side in gold gate; do
  if ! run "$YOSYS" -q -l "$W/$side.log" -s "$W/$side.ys" >/dev/null; then
    [ $side = gate ] && netlist_modules
    echo "lec: Yosys failed on the $side side:"; tail -20 "$W/$side.log"; exit 2
  fi
done
netlist_modules
structure gold
structure gate
if [ -n "${LEC_STRUCTURE_ONLY:-}" ]; then
  echo "LEC_STRUCTURE_ONLY: the structural checks pass; stopped before step 2b (exit 3)"; exit 3
fi
grep -E "^Found FSM state register" "$W/gold.log" | sed 's/^Found /  gold: Yosys recodes the /'

# 2b. the FSM recoding, proved on the whole RTL: the RTL against itself
# recoded, the state registers matched through the encodings fsm wrote
# (equiv_make -encfile), by induction; the macros cut to ports
{
  cat "$W/gold_read.ys"
  cat <<EOF
memory -nomap
memory_map
opt_clean
design -save orig
fsm -encfile $W/fsm.enc
opt_clean
expose -evert t:RM_*
rename $TOP gate
design -stash gate
design -load orig
expose -evert t:RM_*
rename $TOP gold
design -copy-from gate -as gate gate
equiv_make -encfile $W/fsm.enc gold gate equiv
hierarchy -top equiv
async2sync
equiv_simple -undef
equiv_struct
equiv_simple -undef -seq 2
equiv_induct -undef -seq 2
tee -o $W/fsm_status.txt equiv_status
equiv_status -assert
EOF
} > "$W/fsm.ys"
run "$YOSYS" -q -l "$W/fsm.log" -s "$W/fsm.ys" >/dev/null 2>&1
rc=$?
fsm_n=$(grep -c '^\.fsm' "$W/fsm.enc" 2>/dev/null)
fsm_p=$(grep -oE "[0-9]+ are proven and [0-9]+ are unproven" "$W/fsm_status.txt" 2>/dev/null)
echo "FSM recoding: ${fsm_n:-0} state registers; $fsm_p (\$equiv points, the RTL against itself recoded)"
if [ $rc -ne 0 ] || ! grep -q "Equivalence successfully proven" "$W/fsm_status.txt" 2>/dev/null; then
  echo "lec: the FSM recoding is not proven:"; grep -E "Unproven|ERROR" "$W/fsm.log" | head -20
  echo "lec: cannot check the netlist (exit 2)"; exit 2
fi
if ! diff <(sed 's/^\.fsm [^ ]* /.fsm /' "$W/gold_fsm.enc" | sort) \
          <(sed 's/^\.fsm [^ ]* /.fsm /' "$W/fsm.enc" | sort) >/dev/null; then
  echo "lec: the gold flow recoded other FSMs than step 2b proved:"
  diff "$W/gold_fsm.enc" "$W/fsm.enc"; exit 2
fi

# 3. pair the flops and cut at flops and macros
run python3 -I "$HERE/lec.py" "$W/gold.json" "$W/gate.json" "$W"
rc=$?
if [ $rc -ne 0 ]; then echo "NOT EQUIVALENT (refused, or flops or macros unpaired: above)"; exit $rc; fi
rm -f "$W/gold.json" "$W/gate.json"

# 4. prove every cut point
cat > "$W/equiv.ys" <<EOF
read_json $W/gold_cut.json
read_json $W/gate_cut.json
equiv_make gold gate equiv
hierarchy -top equiv
equiv_simple -undef
tee -o $W/status.txt equiv_status
equiv_status -assert
EOF
run "$YOSYS" -q -l "$W/equiv.log" -s "$W/equiv.ys" >/dev/null 2>&1
rc=$?
total=$(grep -oE "Found [0-9]+ \\\$equiv cells" "$W/status.txt" | grep -oE "[0-9]+" | head -1)
proven=$(grep -oE "[0-9]+ are proven" "$W/status.txt" | grep -oE "[0-9]+" | head -1)
secs=$(( $(date +%s) - T0 ))
echo "runtime ${secs} s, peak memory $((peak / 1024)) MB (largest single step)"
if [ -z "$total" ] || [ -z "$proven" ]; then
  echo "lec: no equiv_status result (Yosys exit $rc):"; tail -20 "$W/equiv.log"; exit 2
fi
echo "proven $proven of $total equivalence points (every flop's data, clock and reset, every macro pin, every output, every removed flop's obligation)"
if [ "$proven" != "$total" ] || [ "$total" -eq 0 ] || [ $rc -ne 0 ]; then
  echo "UNPROVEN points:"
  grep -E "Unproven" "$W/status.txt" | head -40
  echo "NOT EQUIVALENT"
  exit 1
fi
echo "EQUIVALENT"
