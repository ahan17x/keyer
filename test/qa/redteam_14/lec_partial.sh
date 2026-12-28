#!/bin/bash
# lec_partial.sh NETLIST RTLROOT OUTREGEX WORKDIR
# run.sh's steps 0-3 unchanged (the check's own cells.py, check_cells.py and
# lec.py, the same Yosys scripts), step 2b skipped (it reads only the RTL), and
# step 4 restricted to the cut points whose output-port name matches OUTREGEX
# (every input kept, every cell kept: the same drivers, the same cones).
set -u
CHK=${CHK:?set CHK to a checkout's formal/lec}
PDK=${PDK:?set PDK to a folder with sg13cmos5l_stdcell.v and sg13cmos5l_udp.v}
NETLIST=$1; ROOT=$2; RE=$3; W=$4; SRC=$ROOT/src; TOP=tt_um_ahan17x_keyer
rm -rf "$W"; mkdir -p "$W"
python3 -I $CHK/cells.py $PDK/sg13cmos5l_stdcell.v "$NETLIST" > "$W/cells_lec.v" || exit 2
python3 -I $CHK/check_cells.py $PDK/sg13cmos5l_stdcell.v $PDK/sg13cmos5l_udp.v "$NETLIST" "$W/cells" > "$W/check_cells.txt"; rc=$?
tail -1 "$W/check_cells.txt"; [ $rc -ne 0 ] && exit $rc
FILES=$(python3 -I - "$ROOT/info.yaml" <<'PY'
import re, sys
text = open(sys.argv[1]).read()
block = re.search(r"^  source_files:\n((?:    - .*\n)+)", text, re.M).group(1)
print(" ".join(f for f in re.findall(r'- "?([^"\n]+?)"?\s*$', block, re.M) if f.endswith(".v")))
PY
)
CHPARAM=$(python3 -I -c '
import json, sys
p = json.load(open(sys.argv[1])).get("SYNTH_PARAMETERS", [])
print(" ".join("-set %s %s" % tuple(x.split("=", 1)) for x in p))' "$SRC/config.json")
MACROS="$SRC/RM_IHPSG13_1P_512x16_c2_bm_bist.v $SRC/RM_IHPSG13_1P_256x16_c2_bm_bist.v"
{
  echo "read_verilog -I$SRC $(for f in $FILES; do printf '%s ' "$SRC/$f"; done)"
  echo "read_verilog -lib $MACROS"
  [ -n "$CHPARAM" ] && echo "chparam $CHPARAM $TOP"
  printf 'hierarchy -check -top %s\nproc\nflatten -noscopeinfo\nopt_expr\nopt_clean\n' $TOP
  printf 'fsm -encfile %s/gold_fsm.enc\nopt_clean\nmemory -nomap\nmemory_map\nopt_expr\nopt_clean\ndffunmap\ntechmap\nopt_clean\nwrite_json %s/gold.json\n' "$W" "$W"
} > "$W/gold.ys"
printf 'read_verilog %s/cells_lec.v\nread_verilog -lib %s\nread_verilog %s\nhierarchy -check -top %s\nproc\nflatten -noscopeinfo\nopt_clean\ntechmap\nopt_clean\nwrite_json %s/gate.json\n' "$W" "$MACROS" "$NETLIST" $TOP "$W" > "$W/gate.ys"
for side in gold gate; do nice -n 19 yosys -q -l "$W/$side.log" -s "$W/$side.ys" >/dev/null || { echo "yosys failed on $side"; tail -5 "$W/$side.log"; exit 2; }; done
nice -n 19 python3 -I $CHK/lec.py "$W/gold.json" "$W/gate.json" "$W" || { echo "lec.py exit $?"; exit 1; }
python3 -I - "$W" "$RE" <<'PY'
import json, re, sys
w, rx = sys.argv[1], re.compile(sys.argv[2])
for side in ("gold", "gate"):
    d = json.load(open(f"{w}/{side}_cut.json"))
    m = d["modules"][side]
    m["ports"] = {p: v for p, v in m["ports"].items() if v["direction"] == "input" or rx.search(p)}
    json.dump(d, open(f"{w}/{side}_sel.json", "w"))
print("kept outputs:", sum(1 for p, v in m["ports"].items() if v["direction"] == "output"))
PY
printf 'read_json %s/gold_sel.json\nread_json %s/gate_sel.json\nequiv_make gold gate equiv\nhierarchy -top equiv\nequiv_simple -undef\ntee -o %s/status.txt equiv_status\n' "$W" "$W" "$W" > "$W/equiv.ys"
nice -n 19 yosys -q -l "$W/equiv.log" -s "$W/equiv.ys" >/dev/null 2>&1
grep -E "Found [0-9]+ .equiv|are proven|successfully" "$W/status.txt"; grep -E "Unproven" "$W/status.txt" | head -10
