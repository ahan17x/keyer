#!/usr/bin/env bash
# QA's whole suite, one command (Ahan, 2026-12-22, QA_LOG Q-008 item 9:
# part of the gate for the repo move, run on the frozen tree and again in
# the new repo). Exit 0 only if every part matches its recorded
# expectation.
#
#   test/qa/run_all.sh          # quick: about 15 minutes on one machine
#   test/qa/run_all.sh --full   # also the race sweep (Q-008 item 3)
#
# Parts:
#   1. every QA cocotb module (test/qa/test_*.py) on the hybrid; a failing
#      test must be listed in test/qa/expected_failures.txt (an open bug),
#      and a listed test that passes is reported (fixed: update the list)
#   2. every reproducer in test/qa/repro/*.json against its "expect"
#      (agree or diverge), model against RTL
#   3. the formal covers of the unreachable default arms
#   4. pytest of test/qa/timing (the timing-checker fuzz), if present
#   5. a short fuzz shard (no divergence)
#   6. --full: the race sweep, no divergence
# Needs on PATH: python3 with cocotb, verilator, iverilog, yowasp-sby (or
# SBY=...), verilator_coverage not needed.
set -u
cd "$(dirname "$0")/../.."
ROOT=$PWD
FULL=0; [ "${1:-}" = "--full" ] && FULL=1
OUT=${QA_OUT:-$ROOT/test/qa/run_all_out}
mkdir -p "$OUT"
bad=0
note() { echo "== $*"; }
fail() { echo "FAIL: $*"; bad=1; }

HARNESS=$ROOT/test/qa/fuzz/obj/harness
if [ ! -x "$HARNESS" ]; then
  note "building the fuzz harness"
  test/qa/fuzz/build.sh "$ROOT/test/qa/fuzz/obj" > "$OUT/build.log" 2>&1 || fail "harness build (see $OUT/build.log)"
fi

note "1. QA cocotb modules"
for f in test/qa/test_*.py; do
  m=$(basename "$f" .py)
  rm -f test/qa/results.xml
  make -C test/qa MODULE="$m" > "$OUT/$m.log" 2>&1
  python3 - "$m" test/qa/results.xml test/qa/expected_failures.txt <<'PY' || bad=1
import sys, xml.etree.ElementTree as ET
m, xmlf, expf = sys.argv[1:4]
exp = {l.split()[0]: l.split()[1] for l in open(expf) if l.strip() and not l.startswith("#")}
try:
    cases = ET.parse(xmlf).getroot().iter("testcase")
except Exception as e:
    print("FAIL: %s wrote no results.xml (%r)" % (m, e)); sys.exit(1)
rc, n = 0, 0
for c in cases:
    n += 1
    name = c.get("name")
    failed = c.find("failure") is not None or c.find("error") is not None
    if failed and name not in exp:
        print("FAIL: %s %s failed (not an expected failure)" % (m, name)); rc = 1
    elif failed:
        print("   expected failure: %s (%s)" % (name, exp[name]))
    elif name in exp:
        print("FAIL: %s %s passes but is listed for %s: fixed? update test/qa/expected_failures.txt" % (m, name, exp[name])); rc = 1
print("   %s: %d tests" % (m, n))
sys.exit(rc)
PY
done

note "2. reproducers"
for f in test/qa/repro/*.json; do
  want=$(python3 -c "import json,sys;print(json.load(open(sys.argv[1])).get('expect','agree'))" "$f")
  if python3 tools/qa/fuzz.py replay "$f" --harness "$HARNESS" > "$OUT/$(basename "$f").out" 2>&1; then got=agree; else got=diverge; fi
  if grep -q '"error"\|Traceback' "$OUT/$(basename "$f").out"; then got=error; fi
  [ "$got" = "$want" ] && echo "   $f: $got" || fail "$f: $got, expected $want"
done

note "3. formal covers of unreachable default arms"
test/qa/formal/run_defaults.sh > "$OUT/formal.log" 2>&1 || fail "run_defaults.sh (see $OUT/formal.log)"
tail -n +1 "$OUT/formal.log" | grep -E '^[a-z0-9_]+: ' | sed 's/^/   /'

note "4. timing-checker fuzz"
if [ -d test/qa/timing ]; then
  python3 -m pytest -q -p no:cacheprovider test/qa/timing > "$OUT/timing.log" 2>&1 || fail "pytest test/qa/timing (see $OUT/timing.log)"
  tail -1 "$OUT/timing.log" | sed 's/^/   /'
fi

note "5. fuzz smoke shard"
rm -rf "$OUT/fuzz"
python3 tools/qa/fuzz.py shard --seed 4242 --budget 300 -j 2 --cycles 200000 --harness "$HARNESS" --out "$OUT/fuzz" > /dev/null 2>&1
python3 -c "
import json,sys; s=json.load(open('$OUT/fuzz/summary.json'))
print('   %d runs, %d compared cycles, %d divergences, %d errors' % (s['runs'], s['compared'], s['divergences'], s['errors']))
sys.exit(1 if s['divergences'] or s['errors'] or not s['runs'] else 0)" || fail "fuzz smoke shard"

if [ $FULL = 1 ]; then
  note "6. race sweep"
  rm -rf "$OUT/race"
  python3 tools/qa/race.py sweep -j 2 --harness "$HARNESS" --out "$OUT/race" > "$OUT/race.log" 2>&1
  python3 tools/qa/race.py report "$OUT/race" > /dev/null || fail "race sweep (see $OUT/race.log)"
  tail -1 "$OUT/race.log" | sed 's/^/   /'
fi

[ $bad = 0 ] && echo "QA suite: PASS" || echo "QA suite: FAIL"
exit $bad
