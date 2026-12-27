#!/bin/bash
# Builds the Keyer bitstream for the Tang Primer 25K Dock (GW5A-LV25MG121,
# 50 MHz) with the open Gowin flow and prints the resource and timing summary.
#
#   bash fpga/tangprimer25k/build.sh                                  # synthesis, place and route, bitstream
#   openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs        # load into SRAM (lost at power-off)
#   openFPGALoader -b tangprimer25k -f fpga/tangprimer25k/build/keyer.fs     # write the flash
#
# MHZ=60: the core at 60 MHz, the ASIC's clock, from the FPGA's PLL (50 MHz
# x 24 / 20; keyer_tangprimer25k_pll60.v wraps the unchanged wrapper). The
# bitstream is build/keyer_60.fs, the intermediates are in build/60/, and
# nextpnr's constraint is 60 MHz: MHZ=60 NCORES=3 bash fpga/tangprimer25k/build.sh
#
# Tools: yosys (synth_gowin -family gw5a), nextpnr-himbaechel with the
# GW5A-25A chip database, gowin_pack from Project Apicula (pip install
# apycula; the repo's .venv has it). docs/SETUP.md section 4.
set -euo pipefail
cd "$(dirname "$0")"
ROOT=../..
[ -d "$ROOT/.venv/bin" ] && PATH="$PATH:$ROOT/.venv/bin"
for t in yosys nextpnr-himbaechel gowin_pack; do
  command -v "$t" >/dev/null || { echo "$t not found (docs/SETUP.md, section 4)"; exit 1; }
done
SRC=$ROOT/src
MHZ=${MHZ:-50}
case "$MHZ" in
  50) TOP=keyer_tangprimer25k;       TOPSRC="";                             W=build ;;
  60) TOP=keyer_tangprimer25k_pll60; TOPSRC="keyer_tangprimer25k_pll60.v"; W=build/60 ;;
  *)  echo "MHZ=$MHZ: 50 (the crystal) or 60 (the PLL)"; exit 1 ;;
esac
FREQ=${FREQ:-$MHZ}
NCORES=${NCORES:-2}   # tiles (the top's parameter, D-062); NCORES=3 for the three-core bench (D-069)
mkdir -p "$W"

# USB=1: the USB keyboard run (docs/BENCH.md 8.12). The same design with the
# FPGA's weak pull-ups off on J4-9 and J4-10 (uio4 = D+, uio5 = D-): a
# low-speed device idles with D- high through an external 1.5 kohm and D+
# low (docs/FACTS.md U14), and a pull-up on D+ would hold it up. The
# constraint file is generated from tangprimer25k.cst, so the pins stay
# defined in one place; the bitstream is build/keyer_usb.fs.
CST=tangprimer25k.cst
OUT=keyer
if [ "${USB:-0}" = 1 ]; then
  sed -E '/^IO_PORT "j4\[(4|5)\]"/s/PULL_MODE=UP/PULL_MODE=NONE/' tangprimer25k.cst > build/tangprimer25k_usb.cst
  [ "$(grep -c '^IO_PORT "j4\[[45]\]".*PULL_MODE=NONE' build/tangprimer25k_usb.cst)" = 2 ] ||
    { echo "USB=1: the pull-ups of j4[4] and j4[5] were not found in tangprimer25k.cst"; exit 1; }
  CST=build/tangprimer25k_usb.cst
  OUT=keyer_usb
fi
[ "$MHZ" = 50 ] || OUT=${OUT}_$MHZ

# The design sources are the ASIC's, unchanged; KEYER_IMEM_FLOPS selects the
# behavioural program memory, which maps to block RAM. The four 16-entry
# FIFOs are put in block RAM too (ram_style, set here: Yosys would choose
# flip-flops for so small a memory); the RTL is not edited.
yosys -q -l $W/synth.log -p "
  read_verilog -DKEYER_IMEM_FLOPS -I$SRC \
    $SRC/keyer_fifo.v $SRC/keyer_imem.v $SRC/keyer_pins.v $SRC/keyer_core.v \
    $SRC/keyer_host.v $SRC/keyer_capture.v $SRC/keyer_ser.v $SRC/keyer_tile.v $SRC/keyer_front.v $SRC/keyer_xbar.v $SRC/tt_um_ahan17x_keyer.v \
    keyer_uart_spi_bridge.v keyer_tangprimer25k.v $TOPSRC
  chparam -set NCORES $NCORES tt_um_ahan17x_keyer
  hierarchy -top $TOP
  setattr -set ram_style \"block\" keyer_fifo/m:mem
  synth_gowin -top $TOP -family gw5a -nolutram -noalu -json $W/keyer.json
  tee -o $W/stat.txt stat"

nextpnr-himbaechel --json $W/keyer.json --write $W/keyer_pnr.json \
  --device GW5A-LV25MG121NES --vopt cst="$CST" --vopt sspi_as_gpio \
  --freq "$FREQ" --seed "${SEED:-1}" --report $W/report.json -l $W/pnr.log -q

# J6 pins 7 and 9 (H8, G7) are also the slave-SPI configuration pins; as in
# Apicula's own Primer 25K recipe, they and the CPU pins are released as GPIO
gowin_pack --sspi_as_gpio --cpu_as_gpio -d GW5A-25A -o "build/$OUT.fs" $W/keyer_pnr.json

python3 - "$FREQ" "$W" <<'PY'
import json, re, sys
W = sys.argv[2]
r = json.load(open(W + "/report.json"))
u = r["utilization"]
stat = open(W + "/stat.txt").read()
def total(prefix):
    return sum(int(n) for name, n in re.findall(r"^\s+(\w+)\s+(\d+)\s*$", stat, re.M) if re.match(prefix, name)) or \
           sum(int(n) for n, name in re.findall(r"^\s+(\d+)\s+(\w+)\s*$", stat, re.M) if re.match(prefix, name))
print("Synthesis: %d LUT, %d flip-flops, %d ALU, %d block RAM cells" % (
    total(r"LUT[1-4]$"), total(r"DFF"), total(r"ALU$"), total(r"(SP|SDP|DP|SDPB|DPB|DPX9B|SDPX9B|SPX9)$")))
for k in sorted(u):
    if u[k]["used"]:
        print("Placed:    %-12s %6d of %6d" % (k, u[k]["used"], u[k]["available"]))
for clk, f in r["fmax"].items():
    print("Timing:    %s: %.1f MHz achieved, %.1f MHz required (nextpnr)" % (clk, f["achieved"], f["constraint"]))
PY
echo "Bitstream: fpga/tangprimer25k/build/$OUT.fs"
