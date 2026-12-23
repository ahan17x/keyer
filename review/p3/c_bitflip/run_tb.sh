#!/bin/bash
# review/p3/c_bitflip/run_tb.sh: the self-checking bench of the flip unit on the
# scratch crossbar, for four builds. Icarus Verilog; a few seconds.
set -u
cd "$(dirname "$0")"
T=${T:-$(mktemp -d)}
for cfg in "2 2 0 1" "1 1 0 1" "2 2 2 1" "2 1 0 0"; do
  set -- $cfg
  iverilog -g2005 -o "$T/tb.vvp" -s tb_flip -Ptb_flip.NB=$1 -Ptb_flip.MB=$2 -Ptb_flip.DB=$3 -Ptb_flip.SHADOW=$4 \
      tb_flip.v rtl/keyer_xbar.v rtl/keyer_flip.v || exit 1
  echo "== NB=$1 MB=$2 DB=$3 SHADOW=$4"
  vvp -n "$T/tb.vvp" | grep -v '^$'
done
