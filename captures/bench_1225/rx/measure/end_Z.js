var D = "captures/bench_1225/rx/measure/";
var st = File(D + "end_Z.txt");
st.writeLine("probe " + Device.name + " " + Device.isConnected());
try {
  var names = ["DIO91", "DIO92", "DIO93", "DIO94", "DIO95"];
  for (var i = 0; i < names.length; i++) { var o = Patterns.Channels[names[i]]; o.Output.text = "TS"; o.Type.text = "Constant"; o.Constant.text = "Z"; o.Idle.text = "Z"; }
  var a = []; for (var k = 0; k < 2048; k++) a.push((k >= 1000 && k < 1004) || k >= 2044 ? 0 : 1);
  for (var i = 0; i < 2; i++) { var c = Patterns.Channels[names[i]]; c.Output.text = "OD"; c.Idle.text = "Z"; c.Type.text = "Custom"; c.Frequency.value = 100e3; c.Samples.value = 2048; c.custom = a; }
  Patterns.States.Trigger.text = "None"; Patterns.States.Wait.value = 0; Patterns.States.Run.value = 0.02048; Patterns.States.Repeat.value = 1;
  Logic.Time.Mode.text = "Record"; Logic.Time.Rate.value = 5e6; Logic.Time.Samples.value = 2500000;
  Logic.Trigger.Trigger.text = "None"; Logic.config();
  Logic.single(); wait(0.2);
  Patterns.run();
  if (!Logic.wait(20)) throw "capture did not complete";
  st.appendLine("patterns " + Patterns.State.text + " idle " + Patterns.Channels.DIO91.Idle.text + " out " + Patterns.Channels.DIO91.Output.text);
  Patterns.stop();
  st.appendLine("captured " + Logic.Time.Samples.real + " at " + Logic.Time.Rate.real);
  Logic.Export(D + "end_Z.csv", "", true, true, true);
} catch (e) { st.appendLine("error " + e); }
st.appendLine("done");
