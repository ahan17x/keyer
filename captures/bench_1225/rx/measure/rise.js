var D = "captures/bench_1225/rx/measure/";
var st = File(D + "rise.txt");
st.writeLine("probe " + Device.name + " " + Device.isConnected());
try {
  var names = ["DIO91", "DIO92", "DIO93", "DIO94", "DIO95"];
  for (var i = 0; i < names.length; i++) { var o = Patterns.Channels[names[i]]; o.Output.text = "TS"; o.Type.text = "Constant"; o.Constant.text = "Z"; o.Idle.text = "Z"; }
  var a = []; for (var k = 0; k < 2048; k++) a.push(k & 1);
  for (var i = 0; i < 2; i++) { var c = Patterns.Channels[names[i]]; c.Output.text = "OD"; c.Idle.text = "1"; c.Type.text = "Custom"; c.Frequency.value = 100e3; c.Samples.value = 2048; c.custom = a; }
  Patterns.States.Trigger.text = "None"; Patterns.States.Wait.value = 0; Patterns.States.Run.value = 0; Patterns.States.Repeat.value = 0;
  Patterns.run();
  wait(0.3);
  Logic.Time.Mode.text = "Repeated";
  Logic.Time.Rate.value = 100e6;
  Logic.Time.Samples.value = 32768;
  Logic.Trigger.Trigger.text = "None";
  Logic.config();
  st.appendLine("logic " + Logic.Time.Mode.text + " " + Logic.Time.Rate.value + " " + Logic.Time.Samples.value);
  Logic.single();
  if (!Logic.wait(10)) throw "capture did not complete";
  Patterns.stop();
  Logic.Export(D + "rise.csv", "", true, true, true);
  st.appendLine("exported");
} catch (e) { st.appendLine("error " + e); }
st.appendLine("done");
