#!/bin/bash
# SEMANTICS 19 (D-085, D-100): a tile built with 256 words is keyer-s0's
# tile with D-100's one fix.
#
#   formal/legacy_s0/equiv.sh [SRC_DIR]     prove (SRC_DIR default: src/)
#   formal/legacy_s0/equiv.sh selftest      four deliberate changes must FAIL
#
# gold: keyer_tile and its modules as they are at tag keyer-s0 (git show
#       keyer-s0:src/..., not renamed), with formal/legacy_s0/d100.patch
#       applied to keyer_core.v (the fetch address mux of DECISIONS D-100,
#       the patch make.sh applies to keyer_s0_core.v), in a Yosys session
#       of their own.
# gate: the tile the top builds for a 256-word tile. SRC_DIR's sources
#       (the 0.7 tile, the keyer_s0_* copies, front end, crossbar, top) are
#       elaborated as tt_um_ahan17x_keyer with NCORES = 3 and MEM512 = 1,
#       the hybrid of D-083; the script checks that tile1.u_tile and
#       tile2.u_tile are keyer_s0_tile and tile0.u_tile is keyer_tile (and
#       that the default MEM512 builds no keyer_s0_tile), then takes
#       keyer_s0_tile, as instantiated there, as the gate.
# SRAM: both sides use the vendored behavioural model of the 256 x 16 macro
#       (macro/RM_IHPSG13_1P_256x16_c2_bm_bist/, FUNCTIONAL path), read with
#       -mem2reg so that its 256 words are flops with the same names on both
#       sides. The 512 x 16 macro (tile 0 only) is a blackbox.
#
# What is proved (as formal/equiv_core.sh does for the core): the two tiles
# have the same flops, by name (the script fails if the lists differ, the
# memory's 4096 bits included), and from equal state and equal inputs every
# flop input and every output is equal: Yosys equiv_make on state and ports
# only (other wire names are hidden first), equiv_simple, equiv_induct,
# equiv_status -assert. Equal outputs from any pair of equal states is an
# unbounded proof that implies equal outputs from reset for every input
# sequence: every pin (uo_out, uio_out, uio_oe; MISO and ID included) in
# every cycle.
#
# This step is exact: no assumption. The tag's tile itself is related to
# the patched one by formal/legacy_s0/fix.sh, under D-100's one assumption
# (no host PC write lands in the cycle the other thread commits START on
# that thread); together the two give SEMANTICS 19's statement.
#
# Prints "proven P of T" and "EQUIVALENT", exits non-zero otherwise.
# Needs git (the tag keyer-s0) and yosys (or yowasp-yosys). EQUIV_KEEP=1
# keeps the work directory.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
SELF=$HERE/$(basename "$0")
ROOT=$(cd "$HERE/../.." && pwd)
REF=keyer-s0
MACRO=$ROOT/macro/RM_IHPSG13_1P_256x16_c2_bm_bist
if command -v yosys >/dev/null 2>&1; then YOSYS=yosys
elif command -v yowasp-yosys >/dev/null 2>&1; then YOSYS=yowasp-yosys
else echo "equiv_s0: no yosys or yowasp-yosys on PATH"; exit 2
fi

if [ "${1:-}" = selftest ]; then
  # Each is one line in the 256-word path; each must make the proof fail.
  #   core: JMPR takes rs[6:0] (a one-bit change in keyer-s0's core)
  #   host: ID's second byte (the ISA version) 4 instead of keyer-s0's 3
  #   top:  a 256-word tile built as keyer_tile (the 0.7 tile)
  #   fix:  the D-100 fetch mux taken out again (keyer-s0's core as tagged)
  status=0
  for m in "keyer_s0_core.v:s/(KEYER_S0_JMPR:\\s*pc_next = )A\\[7:0\\];/\${1}{1'b0, A[6:0]};/" \
           "keyer_s0_core.v:s/assign fetch_addr = fetch_hw \\? host_pc_val : pc_oth;/assign fetch_addr = pc_oth;/" \
           "keyer_s0_isa.vh:s/(define KEYER_S0_ISA_VERSION\\s+)8'd3/\${1}8'd4/" \
           "tt_um_ahan17x_keyer.v:s/keyer_s0_tile u_tile/keyer_tile u_tile/"; do
    f=${m%%:*}; expr=${m#*:}
    M=$(mktemp -d "${TMPDIR:-/tmp}/equiv_s0_mut.XXXXXX")
    cp "$ROOT"/src/*.v "$ROOT"/src/*.vh "$M"/
    perl -pi -e "$expr" "$M/$f"
    if cmp -s "$M/$f" "$ROOT/src/$f"; then echo "EQUIV_S0 selftest $f: the change did not apply ($expr)"; status=1; rm -rf "$M"; continue; fi
    echo "EQUIV_S0 selftest $f: $(diff "$ROOT/src/$f" "$M/$f" | grep '^>' | head -1 | sed 's/^> *//')"
    out=$("$SELF" "$M" 2>&1); rc=$?
    if [ $rc -eq 1 ]; then echo "EQUIV_S0 selftest $f FAIL as expected: $(echo "$out" | grep -E '^proven|check failed' | head -1)"
    else echo "EQUIV_S0 selftest $f: expected FAIL (exit 1), got exit $rc:"; echo "$out" | tail -5; status=1; fi
    rm -rf "$M"
  done
  exit $status
fi

SRC=${1:-$ROOT/src}
git -C "$ROOT" rev-parse -q --verify "$REF^{commit}" >/dev/null ||
  { echo "equiv_s0: no tag $REF in this checkout (git fetch origin tag $REF)"; exit 2; }
TMP=$(mktemp -d "${TMPDIR:-/tmp}/equiv_s0.XXXXXX") || exit 2
if [ -n "${EQUIV_KEEP:-}" ]; then echo "equiv_s0: work directory $TMP"
else trap 'rm -rf "$TMP"' EXIT
fi
mkdir "$TMP/gold"
OLD="keyer_isa.vh keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v"
for f in $OLD; do
  git -C "$ROOT" show "$REF:src/$f" > "$TMP/gold/$f" 2>"$TMP/git.err" ||
    { echo "equiv_s0: cannot read src/$f at $REF:"; cat "$TMP/git.err"; exit 2; }
done
# D-100: the gold is the tag with the one fix (the patch names no keyer_
# identifier, so it applies before the rename as well as after it)
patch -s -o "$TMP/gold/keyer_core.v.p" "$TMP/gold/keyer_core.v" < "$HERE/d100.patch" ||
  { echo "equiv_s0: $HERE/d100.patch does not apply to $REF:src/keyer_core.v"; exit 2; }
mv "$TMP/gold/keyer_core.v.p" "$TMP/gold/keyer_core.v"
NEW="keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v
     keyer_s0_fifo.v keyer_s0_imem.v keyer_s0_pins.v keyer_s0_core.v keyer_s0_host.v keyer_s0_capture.v keyer_s0_ser.v keyer_s0_tile.v
     keyer_front.v keyer_xbar.v tt_um_ahan17x_keyer.v"
for f in $NEW; do [ -f "$SRC/$f" ] || { echo "equiv_s0: no $SRC/$f"; exit 2; }; done
SRAM="read_verilog -DFUNCTIONAL -mem2reg $MACRO/RM_IHPSG13_1P_core_behavioral_bm_bist.v $MACRO/RM_IHPSG13_1P_256x16_c2_bm_bist.v"

# The default MEM512 builds the 0.7 tile everywhere (no keyer_s0_tile).
cat > "$TMP/default.ys" <<YS
read_verilog -lib $SRC/RM_IHPSG13_1P_512x16_c2_bm_bist.v
$SRAM
read_verilog -mem2reg -I$SRC $(for f in $NEW; do printf '%s ' "$SRC/$f"; done)
hierarchy -check -top tt_um_ahan17x_keyer -chparam NCORES 3
select -assert-count 0 tt_um_ahan17x_keyer/t:keyer_s0_tile
select -assert-count 3 tt_um_ahan17x_keyer/t:keyer_tile
YS

# Gold and gate are written by separate Yosys runs (the two ISA headers
# could share a session, but keyer-s0's and today's keyer_* modules could
# not). The state list is written before the internal names are hidden.
hide() {
  cat <<YS
proc
flatten
opt_clean
tee -q -o $TMP/$1.state select -list t:\$*dff* %co:+[Q] w:* %i
select -set keep x:* t:\$*dff* %co:+[Q] w:* %i %u
rename -hide w:* @keep %d
opt_clean
rename $2 $1
write_rtlil $TMP/$1.il
YS
}
{
  echo "$SRAM"
  echo "read_verilog -mem2reg -I$TMP/gold $(for f in ${OLD#keyer_isa.vh }; do printf '%s ' "$TMP/gold/$f"; done)"
  echo "hierarchy -check -top keyer_tile"
  hide gold keyer_tile
} > "$TMP/gold.ys"
{
  echo "read_verilog -lib $SRC/RM_IHPSG13_1P_512x16_c2_bm_bist.v"
  echo "$SRAM"
  echo "read_verilog -mem2reg -I$SRC $(for f in $NEW; do printf '%s ' "$SRC/$f"; done)"
  echo "hierarchy -check -top tt_um_ahan17x_keyer -chparam NCORES 3 -chparam MEM512 1"
  echo "select -assert-count 1 tt_um_ahan17x_keyer/t:keyer_tile tt_um_ahan17x_keyer/tile0.u_tile %i"
  echo "select -assert-count 1 tt_um_ahan17x_keyer/t:keyer_s0_tile tt_um_ahan17x_keyer/tile1.u_tile %i"
  echo "select -assert-count 1 tt_um_ahan17x_keyer/t:keyer_s0_tile tt_um_ahan17x_keyer/tile2.u_tile %i"
  echo "select -assert-count 2 tt_um_ahan17x_keyer/t:keyer_s0_tile"
  echo "hierarchy -top keyer_s0_tile"
  hide gate keyer_s0_tile
} > "$TMP/gate.ys"

for side in default gold gate; do
  "$YOSYS" -q -l "$TMP/$side.log" -s "$TMP/$side.ys" >/dev/null 2>&1 ||
    { echo "equiv_s0: Yosys failed on the $side side (check failed):"; grep -E "ERROR|Assertion" "$TMP/$side.log" | head -5; tail -3 "$TMP/$side.log"; exit 1; }
done

# The lists name the module (keyer_tile/, keyer_s0_tile/): compare the rest.
for side in gold gate; do sed 's|^[^/]*/||' "$TMP/$side.state" | sort > "$TMP/$side.names"; done
if ! diff "$TMP/gold.names" "$TMP/gate.names" >"$TMP/state.diff"; then
  echo "equiv_s0: the state differs between $REF's keyer_tile (<) and the 256-word tile (>):"
  head -20 "$TMP/state.diff"
  echo "proven 0 of 0 (state mismatch)"
  exit 1
fi

cat > "$TMP/equiv.ys" <<YS
read_rtlil $TMP/gold.il
read_rtlil $TMP/gate.il
equiv_make gold gate equiv
hierarchy -top equiv
opt_clean
equiv_simple -seq 2
equiv_induct -seq 2
tee -o $TMP/status.txt equiv_status
equiv_status -assert
YS
start=$(date +%s)
"$YOSYS" -q -l "$TMP/equiv.log" -s "$TMP/equiv.ys" >/dev/null 2>&1
rc=$?
secs=$(( $(date +%s) - start ))

line=$(grep -E "Of those cells [0-9]+ are proven and [0-9]+ are unproven" "$TMP/status.txt" | head -1)
total=$(grep -oE "Found [0-9]+ \\\$equiv cells" "$TMP/status.txt" | grep -oE "[0-9]+" | head -1)
proven=$(echo "$line" | grep -oE "[0-9]+ are proven" | grep -oE "[0-9]+")
nstate=$(wc -l < "$TMP/gold.names" | tr -d ' ')
nmem=$(grep -c 'i_SRAM_1P_behavioral_bm_bist\.memory\[' "$TMP/gold.names")
if [ -z "$total" ] || [ -z "$proven" ]; then
  echo "equiv_s0: no equiv_status result (Yosys exit $rc); last lines of the log:"
  tail -20 "$TMP/equiv.log"
  exit 2
fi
echo "keyer_tile at $REF with d100.patch vs the 256-word tile of $SRC (NCORES 3, MEM512 1): $nstate state signals matched by name ($nmem of them the SRAM's words)"
echo "proven $proven of $total (equivalence points: output and flop bits), ${secs} s"
if [ "$proven" != "$total" ] || [ "$total" -eq 0 ] || [ $rc -ne 0 ]; then
  echo "UNPROVEN points:"
  grep -E "Unproven \\\$equiv|^ *Unproven" "$TMP/status.txt" | head -40
  exit 1
fi
echo "EQUIVALENT"
