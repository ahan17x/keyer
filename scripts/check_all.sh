#!/bin/bash
# Runs every check. `quick` skips the slow cocotb suite and formal proofs.
# Exit status is non-zero if anything fails.
set -u
cd "$(dirname "$0")/.."
# the repo's virtualenv (scripts/setup_mac.sh) provides cocotb, pytest, yowasp-sby
if [ -d .venv ]; then
  export PATH="$PWD/.venv/bin:$PATH"
  # A venv's launchers carry the absolute path they were created at; after a
  # move of the repo they fail with "bad interpreter" (docs/SETUP.md).
  if ! .venv/bin/cocotb-config --version >/dev/null 2>&1; then
    echo ".venv is unusable (repo moved, or packages missing). Run: bash scripts/setup_mac.sh"
    exit 1
  fi
fi
status=0
run() { echo; echo "== $1"; shift; "$@" || { echo "FAILED: $*"; status=1; }; }

run "ISA table self-check and header freshness" bash -c '
  python3 tools/keyer_isa.py >/dev/null &&
  python3 tools/keyer_isa.py --vh | diff -q - src/keyer_isa.vh >/dev/null ||
  { echo "src/keyer_isa.vh is stale: run python3 tools/keyer_isa.py --vh > src/keyer_isa.vh"; exit 1; }'
# D-062's frozen modules changed on purpose in stage 1 (D-071, D-072): the
# 0.7 tile is held to the 0.6.1 one by the SEMANTICS 17 lineage proof in the
# formal section below (formal/lineage_s1.sh). The 0.6.1 tile itself is
# src/keyer_s0_* (the 256-word tile of SEMANTICS 19, D-085): byte for byte
# tag keyer-s0's tile with the keyer_s0_ rename. A shallow clone (the check
# workflow) has no tags, so the tag is fetched from origin when absent.
if ! git rev-parse -q --verify "keyer-s0^{commit}" >/dev/null; then
  git fetch -q --depth=1 origin refs/tags/keyer-s0:refs/tags/keyer-s0 2>/dev/null || true
fi
HAVE_S0_TAG=0
git rev-parse -q --verify "keyer-s0^{commit}" >/dev/null && HAVE_S0_TAG=1
if [ $HAVE_S0_TAG = 1 ]; then
  run "src/keyer_s0_* equal tag keyer-s0's tile, renamed (SEMANTICS 19, D-085)" bash formal/legacy_s0/make.sh --check
else
  echo; echo "(src/keyer_s0_* check skipped: no tag keyer-s0 in this checkout and none fetched)"
fi
run "Python tests (assembler, ISS, firmware on the ISS)" python3 -m pytest tools/ -q
run "Firmware assembles" bash -c 'for f in fw/*.s; do python3 tools/keyerasm.py "$f" -o /dev/null >/dev/null || exit 1; done; echo ok'
# Every RTL source of the chip: the two SRAM blackboxes, the 0.7 tile, keyer-s0's
# tile (keyer_s0_*, SEMANTICS 19), front end, crossbar, top.
RTL="src/RM_IHPSG13_1P_512x16_c2_bm_bist.v src/RM_IHPSG13_1P_256x16_c2_bm_bist.v src/keyer_fifo.v src/keyer_imem.v src/keyer_pins.v src/keyer_core.v src/keyer_host.v src/keyer_capture.v src/keyer_ser.v src/keyer_tile.v src/keyer_s0_fifo.v src/keyer_s0_imem.v src/keyer_s0_pins.v src/keyer_s0_core.v src/keyer_s0_host.v src/keyer_s0_capture.v src/keyer_s0_ser.v src/keyer_s0_tile.v src/keyer_front.v src/keyer_xbar.v src/tt_um_ahan17x_keyer.v"
run "Verilator lint" verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Isrc $RTL --top-module tt_um_ahan17x_keyer
run "Verilator lint, the hybrid (NCORES=3 MEM512=1: tiles 1 and 2 keyer-s0's)" verilator --lint-only -Wall -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Isrc -GNCORES=3 -GMEM512=8\'h01 $RTL --top-module tt_um_ahan17x_keyer
run "Icarus compile" iverilog -g2005 -I src -o /dev/null $RTL
run "Icarus compile, the hybrid" iverilog -g2005 -I src -Ptt_um_ahan17x_keyer.NCORES=3 -Ptt_um_ahan17x_keyer.MEM512=1 -s tt_um_ahan17x_keyer -o /dev/null $RTL
run "Serializer unit bench (test/ser_unit, no golden model)" bash test/ser_unit/run.sh

if [ "${1:-}" != "quick" ]; then
  run "cocotb (host interface + lockstep)" bash -c 'cd test && rm -f results.xml && make clean >/dev/null 2>&1; perl -e "alarm 3600; exec @ARGV" make > make.log 2>&1; grep -E "\*\* test|TESTS=" make.log; if [ ! -f results.xml ]; then echo "make did not produce results.xml; last lines of make.log:"; tail -25 make.log; exit 1; fi; python3 ../scripts/cocotb_results.py results.xml --skips 4'
  # The same suite with three tiles (make NCORES=3, D-069): every test passes
  # unchanged (reset gives tile 0 every pin, SEMANTICS 16.4) and the two
  # N = 3 tests of test_keyer_n.py, skipped above, run. Own log and results.
  run "cocotb at NCORES=3 (three tiles)" bash -c 'cd test && rm -f results_n3.xml && make NCORES=3 COCOTB_RESULTS_FILE=results_n3.xml clean >/dev/null 2>&1; perl -e "alarm 3600; exec @ARGV" make NCORES=3 COCOTB_RESULTS_FILE=results_n3.xml > make_n3.log 2>&1; grep -E "\*\* test|TESTS=" make_n3.log; if [ ! -f results_n3.xml ]; then echo "make did not produce results_n3.xml; last lines of make_n3.log:"; tail -25 make_n3.log; exit 1; fi; python3 ../scripts/cocotb_results.py results_n3.xml --skips 2'
  # Eight tiles, the one test only that build can run (Q23, D-070): the front
  # end's MISO in the cycle that acts on CS_n high, with bit 7 of OWN set.
  # The hybrid chip (SEMANTICS 19, D-085, D-088): tile 0 at 512 words, tiles 1
  # and 2 keyer-s0's 256-word tile; the same tests, the same one skip.
  # Each suite's verdict is scripts/cocotb_results.py: every test of
  # test/Makefile's modules ran, none failed, the build's skip count (BUGS 131).
  run "cocotb, the hybrid (NCORES=3 MEM512=1)" bash -c 'cd test && rm -f results_hyb.xml && make NCORES=3 MEM512=1 COCOTB_RESULTS_FILE=results_hyb.xml clean >/dev/null 2>&1; perl -e "alarm 3600; exec @ARGV" make NCORES=3 MEM512=1 COCOTB_RESULTS_FILE=results_hyb.xml > make_hyb.log 2>&1; grep -E "\*\* test|TESTS=" make_hyb.log; if [ ! -f results_hyb.xml ]; then echo "make did not produce results_hyb.xml; last lines of make_hyb.log:"; tail -25 make_hyb.log; exit 1; fi; python3 ../scripts/cocotb_results.py results_hyb.xml --skips 1'
  run "cocotb at NCORES=8 (Q23)" bash -c 'cd test && rm -f results_n8.xml; perl -e "alarm 1800; exec @ARGV" make NCORES=8 COCOTB_TEST_MODULES=test_keyer_n COCOTB_TEST_FILTER=test_n8 COCOTB_RESULTS_FILE=results_n8.xml > make_n8.log 2>&1; grep -E "\*\* test|TESTS=" make_n8.log; [ -f results_n8.xml ] || { tail -25 make_n8.log; exit 1; }; grep -q "<failure" results_n8.xml && exit 1; grep -q "<skipped" results_n8.xml && exit 1; [ "$(grep -o "<testcase " results_n8.xml | wc -l | tr -d " ")" = "1" ]'
  if command -v yowasp-sby >/dev/null; then
    # A step passes only on sby's own verdict: grepping for "DONE" alone also
    # matches "DONE (FAIL", and the pipeline's status is grep's.
    run "formal: pins" bash -c 'cd formal && rm -rf pins && out=$(yowasp-sby -f pins.sby 2>&1); echo "$out" | grep -E "DONE"; echo "$out" | grep -q "DONE (PASS"'
    run "formal: fifo" bash -c 'cd formal && rm -rf fifo_prove fifo_bmc && out=$(yowasp-sby -f fifo.sby 2>&1); echo "$out" | grep -E "DONE"; [ "$(echo "$out" | grep -c "DONE (PASS")" -eq 2 ] || exit 1; grep -q DATA_CHECK fifo_bmc/model/design.ys || { echo "DATA_CHECK define did not reach the BMC model (vacuous proof)"; exit 1; }'
    run "formal: core (abc pdr)" bash -c 'cd formal && ./run_core_pdr.sh'
    # keyer_core against a git reference (default tag rtl-freeze, the frozen
    # core; QUESTIONS P2: master would be the commit under test in the public
    # repository, a vacuous proof): proves that a core refactor changes no
    # state, flop input or output. EQUIV_REF=<ref> picks another reference,
    # EQUIV_REF=none skips the step (a branch that changes the core's
    # behaviour on purpose). The tag is fetched like keyer-s0 when absent (a
    # shallow CI clone); a checkout without the reference skips it with a
    # message.
    EQUIV_REF=${EQUIV_REF:-rtl-freeze}
    if [ "$EQUIV_REF" = rtl-freeze ] && ! git rev-parse -q --verify "rtl-freeze^{commit}" >/dev/null; then
      git fetch -q --depth=1 origin refs/tags/rtl-freeze:refs/tags/rtl-freeze 2>/dev/null || true
    fi
    if [ "$EQUIV_REF" = none ]; then
      echo; echo "(formal: core equivalence skipped, EQUIV_REF=none)"
    elif git rev-parse -q --verify "$EQUIV_REF^{commit}" >/dev/null; then
      run "formal: keyer_core equivalent to $EQUIV_REF" bash formal/equiv_core.sh "$EQUIV_REF"
    else
      echo; echo "(formal: core equivalence skipped, no git ref '$EQUIV_REF' in this checkout)"
    fi
    run "formal: crossbar (N = 2, 3, 8)" bash -c 'cd formal && rm -rf xbar xbar_n2 xbar_n3 xbar_n8 && out=$(yowasp-sby -f xbar.sby 2>&1); echo "$out" | grep -E "DONE"; [ "$(echo "$out" | grep -c "DONE (PASS")" -eq 3 ]'
    run "formal: SEMANTICS 17 lineage, 0.7 tile against 0.6.1 (bmc + prove)" bash formal/lineage_s1.sh all
    # SEMANTICS 19 (D-085): the 256-word tile the hybrid top builds
    # (NCORES=3 MEM512=1) against tag keyer-s0's keyer_tile, every output and
    # every flop, unbounded (Yosys equiv_*). About 2 min.
    if [ $HAVE_S0_TAG = 1 ]; then
      run "formal: a 256-word tile equals keyer-s0's tile with D-100's fix (SEMANTICS 19)" bash formal/legacy_s0/equiv.sh
      # D-100: that tile against keyer-s0's tile as tagged, under the one
      # assumption (no host PC write in the cycle START starts that thread).
      # k-induction and BMC, about 2.5 min.
      run "formal: a 256-word tile equals keyer-s0's tile under D-100's assumption (SEMANTICS 19)" bash formal/legacy_s0/fix.sh all
    else
      echo; echo "(formal: 256-word tile equivalence skipped, no tag keyer-s0)"
    fi
    # SEMANTICS 18.4's first bullet with the front end in the proof: every
    # PASS/LOOP enable 0 gives keyer-s0's pads (MISO excepted during reads
    # of 0x73-0x75), the host unconstrained. abc pdr, about 1.5 min in all.
    run "formal: crossbar v2 with every enable 0 equals keyer-s0 (N = 2, 3, 8)" bash -c 'cd formal && ./run_pdr.sh enoff.sby n2 n3 n8'
    # SEMANTICS 18.5: front end + crossbar against keyer-s0's copies in
    # formal/legacy_s0_xbar/, byte-identical to tag keyer-s0's src/ (fetched
    # above; a milestone, so the comparison also runs in the public
    # repository, QUESTIONS P1). abc pdr, about 3 min in all.
    if [ $HAVE_S0_TAG = 1 ]; then
      run "formal: legacy_s0_xbar/ equals tag keyer-s0's front end and crossbar" bash -c 'for f in keyer_front.v keyer_xbar.v; do git show keyer-s0:src/$f | cmp -s - formal/legacy_s0_xbar/$f || { echo "formal/legacy_s0_xbar/$f differs from keyer-s0:src/$f"; exit 1; }; done; echo ok'
    else
      echo; echo "(formal: legacy_s0_xbar/ comparison skipped, no tag keyer-s0)"
    fi
    run "formal: crossbar v2 lineage to keyer-s0 (N = 2, 3, 8)" bash -c 'cd formal && ./run_pdr.sh lineage.sby n2 n3 n8'
    run "formal: capture and replay (prove + cover)" bash -c 'cd formal && rm -rf capture_prove capture_cover && out=$(yowasp-sby -f capture.sby 2>&1); echo "$out" | grep -E "DONE"; [ "$(echo "$out" | grep -c "DONE (PASS")" -eq 2 ]'
    # twelve tasks: stuff, crc_any, spi (pdr), crc16, crc32, rt_nrzi, rt_manch (bmc), five covers
    run "formal: serializer (stuffing, CRC, round trip, SPI master; prove + bmc + cover)" bash -c 'cd formal && out=$(./run_ser.sh 2>&1); echo "$out"; [ "$(echo "$out" | grep -c "^SER [a-z0-9_]* PASS$")" -eq 12 ]'
  else
    echo "(formal skipped: yowasp-sby not installed)"
  fi
fi
echo
[ $status -eq 0 ] && echo "ALL CHECKS PASSED" || echo "SOME CHECKS FAILED"
exit $status
