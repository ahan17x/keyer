#!/bin/bash
# One AD3 capture, made by the WaveForms app itself (the SDK sees no device
# on this Mac, BUGS 80): opens the bench workspace, records DIO channels in
# Record mode with no trigger for SECONDS, exports CSV to captures/wf/NAME.csv,
# closes the app.
#
#   bash tools/wf_capture.sh NAME SECONDS [RATE_HZ]      (rate default 500000)
#
# The workspace tools/wf/keyer_bench.dwf3work holds the Logic channels (a
# script cannot add them, docs/BENCH.md 3.1); it is saved once from the GUI.
# Uses the app's command line (-script, -killapp) and Script tool (Logic.Time,
# single, wait, Export) as the bundled help describes (docs/FACTS.md M18).
# Read the result with tools/ad3_capture.py decode or tools/ad3_report.py.
set -u
cd "$(dirname "$0")/.."
WF=/Applications/WaveForms.app/Contents/MacOS/WaveForms
WS=${KEYER_WF_WORKSPACE:-$PWD/tools/wf/keyer_bench.dwf3work}   # "none": no workspace (a test of the flow)
NAME=${1:?usage: wf_capture.sh NAME SECONDS [RATE_HZ]}
SECONDS_=${2:?usage: wf_capture.sh NAME SECONDS [RATE_HZ]}
RATE=${3:-500000}
OUT="$PWD/captures/wf"
mkdir -p "$OUT"
[ -x "$WF" ] || { echo "no WaveForms at $WF"; exit 1; }
[ "$WS" = none ] || [ -f "$WS" ] || { echo "no workspace $WS: save it once from the GUI (docs/BENCH.md 3.1)"; exit 1; }
if pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms" && [ "${KEYER_WF_CLOSE_STALE:-}" = 1 ]; then
  # an unattended sweep: an instance the capture before left open is closed, not a reason to fail (FB-052)
  "$WF" -app 0 -killapp >/dev/null 2>&1 &
disown 2>/dev/null
  for _ in $(seq 1 20); do pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms" || break; sleep 1; done
  pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms" && { pkill -f "WaveForms.app/Contents/MacOS/WaveForms"; sleep 3; }
  pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms" && { pkill -9 -f "WaveForms.app/Contents/MacOS/WaveForms"; sleep 2; }
  echo "WaveForms was still open from the capture before: closed"
fi
if pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms"; then
  echo "WaveForms is running and holds the AD3: quit it first"; exit 1
fi
SAMPLES=$(python3 -c "print(int(round($SECONDS_ * $RATE)))")
STATUS="$OUT/$NAME.status"
rm -f "$STATUS" "$OUT/$NAME.csv"
cat > "$OUT/$NAME.js" <<EOF
// written by tools/wf_capture.sh
var st = File("$STATUS");
st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());
open("Logic");   // opens it only if the workspace has none (Script help)
try {
  Logic.Time.Mode.text = "Record";
  Logic.Time.Rate.value = $RATE;
  Logic.Time.Samples.value = $SAMPLES;
  Logic.Trigger.Trigger.text = "None";
  Logic.config();
  st.appendLine("recording " + Logic.Time.Samples.value + " samples at " + Logic.Time.Rate.value + " Hz");
  Logic.single();
  if (!Logic.wait($SECONDS_ + 30)) throw "the capture did not complete (state " + Logic.State.text + ")";
  st.appendLine("captured " + Logic.Time.Samples.real + " samples at " + Logic.Time.Rate.real + " Hz");
  Logic.Export("$OUT/$NAME.csv", "", true, true, true);
  st.appendLine("exported $OUT/$NAME.csv");
  st.appendLine("done");
} catch (e) { st.appendLine("error " + e); }
EOF
if [ "$WS" = none ]; then
  "$WF" -script "$OUT/$NAME.js" >"$OUT/$NAME.app.log" 2>&1 &
disown 2>/dev/null
else
  "$WF" "$WS" -script "$OUT/$NAME.js" >"$OUT/$NAME.app.log" 2>&1 &
disown 2>/dev/null
fi
LIMIT=$(python3 -c "print(int($SECONDS_) + 90)")
for _ in $(seq 1 "$LIMIT"); do
  grep -qE "^(done|error)" "$STATUS" 2>/dev/null && break
  sleep 1
done
# close the app; -killapp with no instance running would start a new one
if pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms"; then
  "$WF" -app 0 -killapp >/dev/null 2>&1 &
disown 2>/dev/null
  for _ in $(seq 1 6); do pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms" || break; sleep 1; done
  # this script started it: if it does not close when asked, end it (FB-052)
  pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms" && { pkill -f "WaveForms.app/Contents/MacOS/WaveForms"; sleep 3; }
  pgrep -qf "WaveForms.app/Contents/MacOS/WaveForms" && { pkill -9 -f "WaveForms.app/Contents/MacOS/WaveForms"; sleep 2; }
fi
cat "$STATUS" 2>/dev/null || echo "no status: the script did not run (see $OUT/$NAME.app.log)"
grep -q "^done" "$STATUS" 2>/dev/null || exit 1
case "$(head -12 "$OUT/$NAME.csv" | grep -v '^#' | grep -v '^$' | head -1)" in
  *,*) ;;
  *) echo "the export has a time column only: the workspace has no Logic channels"; exit 1 ;;
esac
