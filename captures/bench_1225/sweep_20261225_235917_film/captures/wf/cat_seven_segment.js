// written by tools/wf_capture_buf.sh
var st = File("/Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/cat_seven_segment.status");
st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());
open("Logic");
try {
  Logic.Time.Position.value = Logic.Time.Samples.value / Logic.Time.Rate.value / 2 - 250 * 1e-6; Logic.config(); st.appendLine("position " + Logic.Time.Position.value + " s, 250 us before the trigger");
  st.appendLine("mode " + Logic.Time.Mode.text + ", " + Logic.Time.Samples.value + " samples at " + Logic.Time.Rate.value + " Hz, trigger " + Logic.Trigger.Trigger.text);
  Logic.single();
  st.appendLine("armed");
  if (!Logic.wait(20)) throw "no trigger within 20 s (state " + Logic.State.text + ")";
  st.appendLine("captured " + Logic.Time.Samples.real + " samples at " + Logic.Time.Rate.real + " Hz");
  Logic.Export("/Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/cat_seven_segment.csv", "", true, true, true);
  st.appendLine("exported /Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/cat_seven_segment.csv");
  st.appendLine("done");
} catch (e) { st.appendLine("error " + e); }
