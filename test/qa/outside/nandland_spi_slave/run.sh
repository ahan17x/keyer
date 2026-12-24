#!/usr/bin/env bash
# QA's independent check of docs/outside_cores.md's claim about nandland's SPI_Slave (Q-009 item 2).
# Fetches nandland/spi-slave at its current master (e12af34 on 2026-12-24) into a temporary
# directory, runs QA's own minimal tests with Icarus, and the same tests on three one-line
# variants of the core that separate the two causes. Needs git and iverilog. About 5 s.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
git clone -q https://github.com/nandland/spi-slave.git "$W/spi-slave"
git -C "$W/spi-slave" checkout -q "${REV:-e12af3489df78d30dd745b00d163a3848bdcea69}"
S="$W/spi-slave/Verilog/source/SPI_Slave.v"
echo "== nandland SPI_Slave at $(git -C "$W/spi-slave" rev-parse --short HEAD), SPI_MODE 0"
iverilog -g2012 -o "$W/m0" "$HERE/tb_mode0.v" "$S" && vvp -n "$W/m0" | grep -v "finish called"
sed '154s/posedge w_SPI_Clk/negedge w_SPI_Clk/' "$S" > "$W/edge.v"
sed "158s/3'b111;/3'b110;/" "$S" > "$W/count.v"
sed -e '154s/posedge w_SPI_Clk/negedge w_SPI_Clk/' -e "158s/3'b111;/3'b110;/" "$S" > "$W/both.v"
for v in "$S:as published" "$W/edge.v:MISO block on negedge (:154)" "$W/count.v:TX count restarts at 6, bit 7 preloaded (:158)" "$W/both.v:both"; do
  f=${v%%:*}; name=${v#*:}; echo "== $name"
  for m in 0 1 2 3; do iverilog -g2012 -P tbm.MODE=$m -o "$W/x" "$HERE/tb_modes.v" "$f" && vvp -n "$W/x" | grep "^mode"; done
done
