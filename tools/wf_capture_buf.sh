#!/bin/bash
# One AD3 capture into the Logic Analyzer's buffer (BENCH 8.5: protocols
# too fast for Record mode's ~1 MS/s, FACTS M15), made by the WaveForms app.
# Unlike tools/wf_capture.sh it sets nothing: the mode (Repeated), the
# rate, the number of samples (at most 32 Ki a channel, FACTS_PROTOCOLS B2)
# and the trigger come from a workspace saved once from the GUI. It opens
# the workspace, arms one acquisition, writes "armed" to the status file
# (the runner starts the firmware then), waits up to SECONDS for the
# trigger, exports CSV to captures/wf/NAME.csv and closes the app.
#
#   bash tools/wf_capture_buf.sh NAME SECONDS
#
# Uses only the Script calls tools/wf_capture.sh uses (open, Logic.single,
# Logic.wait, Logic.Export, FACTS M18).
set -u
cd "$(dirname "$0")/.."
WF=/Applications/WaveForms.app/Contents/MacOS/WaveForms
WS=${KEYER_WF_WORKSPACE:-$PWD/tools/wf/keyer_catalogue_fast.dwf3work}
NAME=${1:?usage: wf_capture_buf.sh NAME SECONDS}
SECONDS_=${2:?usage: wf_capture_buf.sh NAME SECONDS}
OUT="$PWD/captures/wf"
PRE_US=${KEYER_WF_PRE_US:-}        # microseconds kept before the trigger; empty: as the workspace has it
POSITION_JS=""
if [ -n "$PRE_US" ]; then          # Script help: Logic.Time.Position.value (the middle of the buffer, from the trigger)
  POSITION_JS="  Logic.Time.Position.value = Logic.Time.Samples.value / Logic.Time.Rate.value / 2 - $PRE_US * 1e-6; Logic.config(); st.appendLine(\"position \" + Logic.Time.Position.value + \" s, $PRE_US us before the trigger\");"
fi
mkdir -p "$OUT"
[ -x "$WF" ] || { echo "no WaveForms at $WF"; exit 1; }
[ -f "$WS" ] || { echo "no workspace $WS: save it once from the GUI (docs/BENCH.md 8.5)"; exit 1; }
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
STATUS="$OUT/$NAME.status"
rm -f "$STATUS" "$OUT/$NAME.csv"
cat > "$OUT/$NAME.js" <<EOF
// written by tools/wf_capture_buf.sh
var st = File("$STATUS");
st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());
open("Logic");
try {
$POSITION_JS
  st.appendLine("mode " + Logic.Time.Mode.text + ", " + Logic.Time.Samples.value + " samples at " + Logic.Time.Rate.value + " Hz, trigger " + Logic.Trigger.Trigger.text);
  Logic.single();
  st.appendLine("armed");
  if (!Logic.wait($SECONDS_)) throw "no trigger within $SECONDS_ s (state " + Logic.State.text + ")";
  st.appendLine("captured " + Logic.Time.Samples.real + " samples at " + Logic.Time.Rate.real + " Hz");
  Logic.Export("$OUT/$NAME.csv", "", true, true, true);
  st.appendLine("exported $OUT/$NAME.csv");
  st.appendLine("done");
} catch (e) { st.appendLine("error " + e); }
EOF
"$WF" "$WS" -script "$OUT/$NAME.js" >"$OUT/$NAME.app.log" 2>&1 &
disown 2>/dev/null
LIMIT=$(python3 -c "print(int($SECONDS_) + 90)")
for _ in $(seq 1 "$LIMIT"); do
  grep -qE "^(done|error)" "$STATUS" 2>/dev/null && break
  sleep 1
done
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
