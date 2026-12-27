// Runs the browser playground's Python exactly as site/playground/index.html
// does, in the same pinned Pyodide (docs/FACTS_PROTOCOLS.md PG1), but under
// Deno instead of a browser: the files of site/playground/files.json go into
// /keyer, glue.py runs, and each request goes through glue's handle().
//
//   deno run -A tools/playground_pyodide.mjs REQUESTS.json [SITE_DIR]
//
// SITE_DIR (default site/playground/) is where `tools/playground.py build`
// put the copies, next to the page's index.html and glue.py.
// REQUESTS.json is a JSON list of the page's requests; the output is a JSON
// list of handle()'s results, in order. tools/test_quickstart.py compares
// them with `python3 tools/playground.py run ... --json`.
// A request with an "op" is the learning box's (tools/playground_learn.py):
// it goes through glue's handle_learn() with SITE_DIR/learn/<id>.json, as
// the page sends it. tools/test_playground_learn.py compares those.
// SPDX-License-Identifier: Apache-2.0
import { loadPyodide } from "npm:pyodide@314.0.8";

const here = new URL(".", import.meta.url).pathname;
const site = (Deno.args[1] || here + "../site/playground") + "/";
const py = await loadPyodide();
const files = JSON.parse(await Deno.readTextFile(site + "files.json"));
for (const rel of files) {
  py.FS.mkdirTree("/keyer/" + rel.split("/").slice(0, -1).join("/"));
  py.FS.writeFile("/keyer/" + rel, await Deno.readTextFile(site + "py/" + rel));
}
const catalogue = await Deno.readTextFile(site + "catalogue.json");
py.runPython(await Deno.readTextFile(site + "glue.py"));
const handle = py.globals.get("handle");
const handleLearn = py.globals.get("handle_learn");
const requests = JSON.parse(await Deno.readTextFile(Deno.args[0]));
const out = [];
for (const req of requests) {
  if (req.op) {
    const speaker = await Deno.readTextFile(site + "learn/" + req.id + ".json");
    out.push(JSON.parse(handleLearn(JSON.stringify(req), speaker)));
  } else {
    out.push(JSON.parse(handle(JSON.stringify(req), catalogue)));
  }
}
// version: Pyodide's; python: Python's own, read as the page reads it for its status line
const python = py.runPython("import sys; sys.version.split()[0]");
console.log(JSON.stringify({ version: py.version, python: python, results: out }));
