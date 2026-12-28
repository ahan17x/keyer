// The page's code path (index.html boot() + runPython()) under real Pyodide in Deno.
// deno run -A pyo.mjs REQUESTS.json SITE_DIR OUT.json [PROBE.py]
import { loadPyodide } from "npm:pyodide@314.0.8";
const site = Deno.args[1] + "/";
const py = await loadPyodide();
const files = JSON.parse(await Deno.readTextFile(site + "files.json"));
for (const rel of files) {
  py.FS.mkdirTree("/keyer/" + rel.split("/").slice(0, -1).join("/"));
  py.FS.writeFile("/keyer/" + rel, await Deno.readTextFile(site + "py/" + rel));
}
const catText = await Deno.readTextFile(site + "catalogue.json");
py.runPython(await Deno.readTextFile(site + "glue.py"));
let probe = null;
if (Deno.args[3]) probe = py.runPython(await Deno.readTextFile(Deno.args[3]));
const requests = JSON.parse(await Deno.readTextFile(Deno.args[0]));
const out = [];
for (const request of requests) {
  const t = Date.now();
  let r;
  try { r = JSON.parse(py.globals.get("handle")(JSON.stringify(request), catText)); }   // as index.html runPython()
  catch (err) { r = { error: String(err) }; }
  r._ms = Date.now() - t;
  out.push(r);
  console.error(request.id, r.error ? "ERROR " + String(r.error).slice(-300) : "ok", r._ms + " ms");
}
await Deno.writeTextFile(Deno.args[2], JSON.stringify({ version: py.version, probe: probe, results: out }));
