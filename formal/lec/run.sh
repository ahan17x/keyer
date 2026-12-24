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
#   1. cells.py models and their Icarus check against the PDK's (check_cells.py)
#   2. Yosys flattens both sides to single-bit gates and flops (gold also
#      gets Yosys's FSM recoding and memory mapping, as synthesis did);
#      2b proves that FSM recoding on the RTL (equiv_induct, -encfile)
#   3. lec.py pairs every flop and cuts both sides at flops and macros
#   4. Yosys proves every cut point equal (equiv_make, equiv_simple -undef,
#      equiv_status -assert)
# Prints the counts and EQUIVALENT, or what differs; exit 0 if equivalent,
# 1 on any difference or unpaired flop, 2 on a tool or setup error.
# LEC_WORK=DIR keeps the work files there (default: a temporary directory,
# deleted). LEC_RTL_ROOT=DIR reads src/ and info.yaml from another checkout
# (the workflow checks the netlist against the commit it was built from). Needs bash, python3, yosys (or yowasp-yosys), iverilog, curl.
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
python3 -I "$HERE/cells.py" "$STDCELL" "$NETLIST" > "$W/cells_lec.v" || exit 2
python3 -I "$HERE/check_cells.py" "$STDCELL" "$UDP" "$NETLIST" "$W/cells" > "$W/check_cells.txt"
rc=$?
tail -1 "$W/check_cells.txt"
if [ $rc -ne 0 ]; then cat "$W/check_cells.txt"; exit $rc; fi

# 2. both sides to flat single-bit logic
FILES=$(python3 -I - "$ROOT/info.yaml" <<'EOF'
import re, sys
text = open(sys.argv[1]).read()
block = re.search(r"^  source_files:\n((?:    - .*\n)+)", text, re.M).group(1)
print(" ".join(f for f in re.findall(r'- "?([^"\n]+?)"?\s*$', block, re.M) if f.endswith(".v")))
EOF
) || exit 2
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
fsm -encfile $W/gold_fsm.enc
opt_clean
memory -nomap
memory_map
opt_expr
opt_clean
dffunmap
techmap
opt_clean
tee -o $W/gold_stat.txt stat
write_json $W/gold.json
EOF
} > "$W/gold.ys"
cat > "$W/gate.ys" <<EOF
read_verilog $W/cells_lec.v
read_verilog -lib $MACROS
read_verilog $NETLIST
hierarchy -check -top $TOP
proc
flatten -noscopeinfo
opt_clean
techmap
opt_clean
tee -o $W/gate_stat.txt stat
write_json $W/gate.json
EOF
for side in gold gate; do
  run "$YOSYS" -q -l "$W/$side.log" -s "$W/$side.ys" >/dev/null ||
    { echo "lec: Yosys failed on the $side side:"; tail -20 "$W/$side.log"; exit 2; }
done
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
if [ $rc -ne 0 ]; then echo "NOT EQUIVALENT (flops or macros unpaired)"; exit $rc; fi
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
