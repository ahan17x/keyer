#!/usr/bin/env bash
# Build a blind writer's sandbox for one protocol (docs/FACTORY.md).
#
# The writer of a protocol's firmware gets only: the chip's manual
# (docs/isa.md and the programmer guides docs/SERIALIZER.md, docs/SPI_MODE3.md
# (F-013) and
# docs/CAPTURE.md, F-002 in docs/FACTORY_LOG.md), the assembler (keyerasm.py
# with keyer_isa.py and keytiming.py), the simulator (keyersim.py, and
# keyersim_n.py when the task needs a second core) and the protocol's
# one-page task sheet. No SEMANTICS.md, no fw/, no other protocol, no
# decoder, no judge.
#
# The sandbox's copy of keyersim.py appends one line to runs.log each time a
# Python process loads it: that count is the "simulator runs" of
# docs/PROTOCOLS.md.
#
# usage: bash scripts/factory_sandbox.sh DIR TASK.md [multi]
set -euo pipefail
DIR=${1:?usage: factory_sandbox.sh DIR TASK.md [multi]}
TASK=${2:?usage: factory_sandbox.sh DIR TASK.md [multi]}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
if [ -e "$DIR" ] && [ -n "$(ls -A "$DIR")" ]; then
  echo "$DIR exists and is not empty" >&2
  exit 1
fi
mkdir -p "$DIR/tools" "$DIR/work"
cp "$ROOT/docs/isa.md" "$DIR/isa.md"
cp "$ROOT/docs/SERIALIZER.md" "$DIR/SERIALIZER.md"
cp "$ROOT/docs/SPI_MODE3.md" "$DIR/SPI_MODE3.md"     # F-013
cp "$ROOT/docs/CAPTURE.md" "$DIR/CAPTURE.md"
cp "$TASK" "$DIR/TASK.md"
for f in keyerasm.py keyer_isa.py keytiming.py keyersim.py; do
  cp "$ROOT/tools/$f" "$DIR/tools/$f"
done
if [ "${3:-}" = multi ]; then
  cp "$ROOT/tools/keyersim_n.py" "$DIR/tools/keyersim_n.py"
fi
cat >> "$DIR/tools/keyersim.py" <<'EOF'


# ---- factory sandbox: count simulator runs (scripts/factory_sandbox.sh) ----
def _factory_count_run():
    import os as _os
    import sys as _sys
    import time as _time
    log = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "runs.log")
    with open(log, "a") as _f:
        _f.write("%s %s\n" % (_time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()), " ".join(_sys.argv)[:200]))


_factory_count_run()
EOF
: > "$DIR/runs.log"
echo "sandbox $DIR: $(cd "$DIR" && find . -type f | sort | tr '\n' ' ')"
