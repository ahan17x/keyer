// written by tools/wf_capture.sh
var st = File("/Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/cat_sle44xx_loop.status");
st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());
open("Logic");   // opens it only if the workspace has none (Script help)
try {
  Logic.Time.Mode.text = "Record";
  Logic.Time.Rate.value = 1000000;
  Logic.Time.Samples.value = 10000000;
  Logic.Trigger.Trigger.text = "None";
  Logic.config();
  st.appendLine("recording " + Logic.Time.Samples.value + " samples at " + Logic.Time.Rate.value + " Hz");
  Logic.single();
  if (!Logic.wait(10 + 30)) throw "the capture did not complete (state " + Logic.State.text + ")";
  st.appendLine("captured " + Logic.Time.Samples.real + " samples at " + Logic.Time.Rate.real + " Hz");
  Logic.Export("/Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/cat_sle44xx_loop.csv", "", true, true, true);
  st.appendLine("exported /Users/ahanshah/Desktop/loom/.claude/worktrees/fw/captures/wf/cat_sle44xx_loop.csv");
  st.appendLine("done");
} catch (e) { st.appendLine("error " + e); }
