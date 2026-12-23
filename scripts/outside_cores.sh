#!/bin/bash
# Fetch the outside cores of docs/outside_cores.md, each at its pinned
# commit, into ~/.cache/keyer-outside/NAME (KEYER_OUTSIDE overrides). No file
# of theirs is copied into this repository; the tests read them from the
# cache. Plain git over https, nothing run from the clones.
#
#   bash scripts/outside_cores.sh            # fetch any that are missing, check every pin
#
# SPDX-License-Identifier: Apache-2.0
set -eu
DIR=${KEYER_OUTSIDE:-$HOME/.cache/keyer-outside}
mkdir -p "$DIR"
# name  url  commit   (docs/outside_cores.md section 2, FACTS_PROTOCOLS OC1 to OC10)
while read -r name url sha; do
  [ -z "$name" ] && continue
  d="$DIR/$name"
  if [ ! -d "$d/.git" ]; then
    git init -q "$d"
    git -C "$d" remote add origin "$url"
  fi
  if [ "$(git -C "$d" rev-parse HEAD 2>/dev/null)" != "$sha" ]; then
    git -C "$d" fetch -q --depth 1 origin "$sha"
    git -C "$d" checkout -q --detach "$sha"
  fi
  got=$(git -C "$d" rev-parse HEAD)
  [ "$got" = "$sha" ] || { echo "$name: at $got, not the pinned $sha"; exit 1; }
  echo "$name $sha"
done <<'EOF'
alexforencich_verilog-i2c  https://github.com/alexforencich/verilog-i2c.git  a65be4045e898a52e791c6ee71f8f79a7cd2e129
freecores_i2c              https://github.com/freecores/i2c.git              3b067f00ccced753b0502024766a51f58f3e04bc
freecores_i2cslave         https://github.com/freecores/i2cslave.git         ffe84e97cf28f93a82f8d1fc56c48c33921867e3
nandland_spi-master        https://github.com/nandland/spi-master.git        1ab581969f8ea2f794072a144b55cd74e5a54f34
nandland_spi-slave         https://github.com/nandland/spi-slave.git         e12af3489df78d30dd745b00d163a3848bdcea69
freecores_spi              https://github.com/freecores/spi.git              1b8aa4c54bd72cc9668f52aafd35698da3378098
alexforencich_verilog-uart https://github.com/alexforencich/verilog-uart.git 1b867e53af738e4a8bc7c839ca2f1c07f40382dc
olofk_uart16550            https://github.com/olofk/uart16550.git            dbc4d72fd5d12423cce84a3520900b3d79bfcd9b
freecores_can              https://github.com/freecores/can.git              470f0e7ab174dfef01a05f5d5ad01f28f6f4dc17
EOF
