// written by tools/wf_capture_buf.sh
var st = File("/Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/devices_stick.status");
st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());
open("Logic");
try {
  st.appendLine("mode " + Logic.Time.Mode.text + ", " + Logic.Time.Samples.value + " samples at " + Logic.Time.Rate.value + " Hz, trigger " + Logic.Trigger.Trigger.text);
  Logic.single();
  st.appendLine("armed");
  if (!Logic.wait(30)) throw "no trigger within 30 s (state " + Logic.State.text + ")";
  st.appendLine("captured " + Logic.Time.Samples.real + " samples at " + Logic.Time.Rate.real + " Hz");
  Logic.Export("/Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/devices_stick.csv", "", true, true, true);
  st.appendLine("exported /Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/devices_stick.csv");
  st.appendLine("done");
} catch (e) { st.appendLine("error " + e); }
