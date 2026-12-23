#!/bin/bash
# review/p3/a_crc/synth_mod.sh: area and a pre-layout timing estimate of one
# module, with the commands of the repo's synth/run_sram.ys (read_verilog;
# hierarchy -check -top; proc; flatten; opt -full; memory -nomap; opt;
# memory_map; opt -full; techmap; opt -fast; dfflibmap; abc; opt_clean; stat).
# Shared by review/p3/a_crc, c_bitflip and d_direct_pass.
#
#   synth_mod.sh OUT TOP SRCDIR "FILES" [HIER_ARGS] [CONE]
#
#   OUT       prefix: OUT.ys OUT.log OUT.stat (area) and OUT.typ.time,
#             OUT.slow.time (ABC `topo; stime -p` on the mapped netlist)
#   TOP       top module
#   SRCDIR    directory of sources (the SRAM blackboxes are read from it when
#             present); FILES are names inside it
#   HIER_ARGS extra arguments to `hierarchy` (e.g. "-chparam NW 16"), or ""
#   CONE      optional: a yosys selection of flop-D / output wires. When given
#             the script times only the logic cone that ends there: flops are
#             turned into ports (async2sync; dffunmap; expose -evert-dff on the
#             flop cells: flop X gives input X.q and output X.d),
#             every other output loses its port flag (delete -output) and its
#             logic is cleaned away, and ABC maps and times what is
#             left. No area is reported for a cone run.
#
# Environment: LIB (typ liberty, required), LIBSLOW (default: the slow
# 1.08 V 125 C file beside it), LOCK (a directory used as a mutex: one yosys
# at a time on the shared Mac).
#
# Area  = `stat -liberty` after the recipe verbatim (abc with its default
#         script for a liberty).
# Time  = the same recipe with ABC's default liberty script written out and
#         `topo; stime -p` appended, once with LIB and once with LIBSLOW.
#         stime's delay is combinational logic only (flop Q / input to flop D
#         / output): no clock-to-Q, no setup, no wires, no clock tree.
set -u
OUT=$1; TOP=$2; SRC=$3; FILES=$4; HIER=${5:-}; CONE=${6:-}
: "${LIB:?set LIB to sg13cmos5l_stdcell_typ_1p20V_25C.lib}"
LIBSLOW=${LIBSLOW:-$(dirname "$LIB")/sg13cmos5l_stdcell_slow_1p08V_125C.lib}
# yosys 0.71's script for `abc -liberty` without -constr/-D/-dff (ABC_COMMAND_LIB
# in passes/techmap/abc.cc; the log of a plain run prints the same lines)
ABCS='strash; &get -n; &fraig -x; &put; scorr; dc2; dretime; strash; &get -n; &dch -f; &nf; &put'
bb=""
for m in RM_IHPSG13_1P_512x16_c2_bm_bist.v RM_IHPSG13_1P_256x16_c2_bm_bist.v; do
  [ -f "$SRC/$m" ] && bb="$bb
read_verilog -lib $SRC/$m"
done
files=""; for f in $FILES; do files="$files $SRC/$f"; done
front="$bb
read_verilog -I$SRC $files
hierarchy -check -top $TOP $HIER
proc; flatten; opt -full; memory -nomap; opt; memory_map; opt -full
techmap; opt -fast"
lock()   { [ -n "${LOCK:-}" ] && until mkdir "$LOCK" 2>/dev/null; do sleep 5; done; }
unlock() { [ -n "${LOCK:-}" ] && rmdir "$LOCK" 2>/dev/null; }

if [ -z "$CONE" ]; then
  cat > "$OUT.ys" <<YS
$front
dfflibmap -liberty $LIB
abc -liberty $LIB
opt_clean
tee -o $OUT.stat stat -liberty $LIB
YS
  lock; yosys -q -l "$OUT.log" "$OUT.ys" >/dev/null 2>&1; rc=$?; unlock
  [ $rc -eq 0 ] || { echo "yosys failed ($OUT.log)"; tail -5 "$OUT.log"; exit 1; }
fi
for corner in typ slow; do
  L=$LIB; [ $corner = slow ] && L=$LIBSLOW
  if [ -z "$CONE" ]; then
    mid="dfflibmap -liberty $L"
  else
    mid="async2sync; dffunmap; expose -evert-dff t:*DFF* t:\$dff %u
select -set keep $CONE
delete -output o:* @keep %d
opt_clean -purge"
  fi
  cat > "$OUT.$corner.ys" <<YS
$front
$mid
abc -liberty $L -script +$(echo "$ABCS" | sed 's/ /,/g; s/;,/;/g');topo;stime,-p
opt_clean
tee -o $OUT.$corner.stat stat -liberty $L
YS
  lock; yosys -l "$OUT.$corner.log" "$OUT.$corner.ys" >/dev/null 2>&1; rc=$?; unlock
  [ $rc -eq 0 ] || { echo "yosys failed ($OUT.$corner.log)"; tail -5 "$OUT.$corner.log"; exit 1; }
  grep -E 'ABC: (WireLoad|Start-point|End-point|Path|Level)|ABC: +[0-9]+ :' "$OUT.$corner.log" > "$OUT.$corner.time"
done

python3 - "$OUT" "$TOP" "${CONE:+cone}" <<'PY'
import re, sys
out, top, cone = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""
def stat(p):
    t = open(p).read()
    cells = re.search(r"^\s*(\d+)\s+[\d.E+]*\s*cells$", t, re.M) or re.search(r"Number of cells:\s+(\d+)", t)
    area = re.search(r"Chip area for (?:top )?module.*?:\s+([\d.]+)", t)
    flops = sum(int(m.group(1)) for m in re.finditer(r"^\s*(\d+)\s+[\d.E+]*\s*\\?sg13cmos5l_(?:s?dfr|dfrbp|sdfb|dlh|dll)\w*$", t, re.M))
    return (int(cells.group(1)) if cells else None, flops, float(area.group(1)) if area else None)
def time(p):
    t = open(p).read()
    m = re.findall(r"Delay\s*=\s*([\d.]+)\s*ps", t)
    lv = re.findall(r"^ABC:\s+(\d+)\s*:", t, re.M)
    return (float(m[-1]) / 1000 if m else None, len(lv))
res = [top]
if not cone:
    c, f, a = stat(out + ".stat")
    res += ["cells %s" % c, "flops %s" % f, "area %.2f um^2" % a]
for corner in ("typ", "slow"):
    d, n = time("%s.%s.time" % (out, corner))
    res.append("%s %s ns" % (corner, ("%.3f" % d) if d is not None else "?"))
print("  ".join(res))
PY
