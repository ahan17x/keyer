#!/usr/bin/env bash
# Clean-machine test (QA_LOG Q-009 item 3): run, in order and verbatim, the
# commands README.md's "How to try it" tells a reader to run, on a fresh
# container image with only the prerequisites the README states.
#
#   tools/qa/clean_steps.sh PART OUTDIR
#     PART minute   the one-minute path ("Python 3.9 or later, nothing to install")
#          full     the full toolchain ("Python 3.11 or later, Icarus Verilog and cocotb")
#          dayone   python3 tools/dayone/run.py ("it needs the micropython binary")
#
# Run from the root of a fresh clone. Every step's output goes to
# OUTDIR/NN.log; OUTDIR/results.md is one table row per step: the command
# exactly as the README gives it, its exit status, seconds, and a note. A
# step that fails only because a tool the README does not state is missing
# is recorded as a finding, the tool installed, and the step run again (the
# retry is its own row), so later steps still run. Owned by the QA session.
set -u
PART=$1; OUT=$2; mkdir -p "$OUT"
QA_TOOLS=${QA_TOOLS:-$(cd "$(dirname "$0")" && pwd)}; export QA_TOOLS
N=0
row() { printf '| %s | `%s` | %s | %s | %s |\n' "$1" "$2" "$3" "$4" "$5" >> "$OUT/results.md"; }
printf '| # | Command (as the README gives it) | Exit | Seconds | Note |\n|---|---|---|---|---|\n' > "$OUT/results.md"
# step NOTE COMMAND: run COMMAND with bash from the clone's root, return its status
step() {
  local note=$1; shift; local cmd=$*
  N=$((N + 1)); local id; id=$(printf '%02d' $N)
  local t0; t0=$(date +%s)
  echo "=== $id: $cmd" | tee "$OUT/$id.log"
  ( bash -c "$cmd" ) >> "$OUT/$id.log" 2>&1; local rc=$?
  local dt=$(( $(date +%s) - t0 ))
  tail -n 25 "$OUT/$id.log"
  row "$id" "$cmd" "$rc" "$dt" "$note"
  return $rc
}
apt_quiet() { DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@" > /dev/null 2>&1; }
note() { N=$((N + 1)); row "$(printf '%02d' $N)" "$1" "-" "-" "$2"; }

case "$PART" in
minute)
  python3 --version > "$OUT/python_version.txt" 2>&1
  note "python3 --version" "$(cat "$OUT/python_version.txt")"
  step "README: one core sends a line of UART" "python3 tools/quickstart.py"
  step "README: a second core flips one bit" "python3 tools/quickstart.py flip"
  step "README: 'Each writes a .vcd waveform into the current directory'" "ls -l *.vcd"
  step "README: the same runs in a browser (build)" "python3 tools/playground.py build"
  # The server is a long-running command; the README says to open the page in a browser.
  # Here: start it, fetch the page and every file it references from the server, stop it.
  python3 -m http.server -d site > "$OUT/http_server.log" 2>&1 &
  SRV=$!; sleep 2
  step "README: python3 -m http.server -d site, then open http://localhost:8000/playground/ (fetched by tools/qa/clean_fetch.py: the page and every local file it names)" \
    "python3 $QA_TOOLS/clean_fetch.py http://localhost:8000/playground/"
  kill $SRV 2>/dev/null
  step "README: assemble a program, listing and timing check" "python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing"
  step "the listing it wrote" "head -5 /tmp/uart.lst"
  step "after the one-minute demo the clone is clean (review m12)" "test -z \"\$(git status --porcelain)\" || { git status --porcelain; exit 1; }"
  ;;
full)
  python3 --version > "$OUT/python_version.txt" 2>&1
  note "python3 --version" "$(cat "$OUT/python_version.txt")"
  note "iverilog -V" "$(iverilog -V 2>&1 | head -1)"
  # README since d8d656c: on Ubuntu python3-venv first, then a venv and pip inside it
  step "README: on Ubuntu, install python3-venv first" "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv > /dev/null && echo installed"
  step "README: the venv and pip lines" "python3 -m venv .venv && . .venv/bin/activate && pip install cocotb pytest"
  export VIRTUAL_ENV="$PWD/.venv" PATH="$PWD/.venv/bin:$PATH"      # what activate leaves in the reader's shell
  step "README: assembler, golden model, firmware on the model (about 40 min)" "python3 -m pytest tools/ -q -p no:cacheprovider"
  if ! step "README: cocotb, the RTL in lockstep with the golden model" "cd test && make"; then
    if ! command -v make > /dev/null; then
      apt_quiet make
      if ! step "finding: make is not a stated prerequisite; installed, retried" "cd test && make" \
          && grep -q "find_libpython was not able" "$OUT/$(printf '%02d' $N).log"; then
        apt_quiet python3-dev
        step "finding: cocotb needs Python's shared library, not a stated prerequisite; python3-dev installed, retried" "cd test && make"
      fi
    fi
  fi
  step "README: assemble a program, listing and timing check" "python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing"
  ;;
dayone)
  step "README: Ubuntu's micropython package" "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq micropython > /dev/null && micropython -c 'import sys; print(sys.version)'"
  step "README: before the chips arrive, the same steps against the chip model (needs the micropython binary)" "python3 tools/dayone/run.py"
  if ! command -v micropython > /dev/null; then
    step "finding: the README does not say where micropython comes from; tried the distribution package" \
      "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq micropython && micropython -c 'import sys; print(sys.version)'" \
      && step "README's command again, micropython from the distribution" "python3 tools/dayone/run.py"
  fi
  ;;
esac
echo; cat "$OUT/results.md"
