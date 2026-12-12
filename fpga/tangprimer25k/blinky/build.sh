#!/bin/bash
# Blinky for the Tang Primer 25K Dock with the open Gowin flow:
# yosys synth_gowin, nextpnr-himbaechel (GW5A-25A chipdb), apicula gowin_pack.
#   bash fpga/tangprimer25k/blinky/build.sh
#   openFPGALoader -b tangprimer25k fpga/tangprimer25k/blinky/build/blinky.fs   # SRAM, lost at power-off
set -euo pipefail
cd "$(dirname "$0")"
ROOT=../../..
[ -d "$ROOT/.venv/bin" ] && PATH="$PATH:$ROOT/.venv/bin"
for t in yosys nextpnr-himbaechel gowin_pack; do
  command -v "$t" >/dev/null || { echo "$t not found (docs/SETUP.md, section 4)"; exit 1; }
done
mkdir -p build
yosys -q -l build/synth.log -p "read_verilog blinky.v; synth_gowin -top blinky -family gw5a -json build/blinky.json"
nextpnr-himbaechel --json build/blinky.json --write build/blinky_pnr.json \
  --device GW5A-LV25MG121NES --vopt cst=blinky.cst --freq 50 -q -l build/pnr.log
gowin_pack -d GW5A-25A -o build/blinky.fs build/blinky_pnr.json
grep -E "Max frequency" build/pnr.log | tail -1
ls -l build/blinky.fs
