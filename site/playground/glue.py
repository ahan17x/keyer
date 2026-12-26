# The playground's own Python glue (FACTORY_LOG F-016 2); everything else it runs is the repository's.
# site/playground/index.html runs it in Pyodide, after copying the files of
# files.json into /keyer in the repository's layout, and calls handle() for
# every run. tools/test_quickstart.py runs this same file in the same
# Pyodide (with Deno) and checks that handle() returns what
# `python3 tools/playground.py run ID --json` prints.
# SPDX-License-Identifier: Apache-2.0
import json
import sys

if "/keyer/tools" not in sys.path:
    sys.path.insert(0, "/keyer/tools")

import playground  # noqa: E402


def handle(request_json, catalogue_json):
    """request: {"id", "flip", "source" (null: the catalogue's), "text", "bit"}."""
    try:
        req = json.loads(request_json)
        return playground.run_json(req["id"], flip=bool(req.get("flip")), source=req.get("source"),
                                   text=req.get("text"), flip_bit=req.get("bit") or "stop",
                                   catalogue_json=catalogue_json)
    except Exception as err:
        # Whatever run_json did not report itself (a RecursionError or a
        # MemoryError from a typed program, say) is this run's error, shown
        # by the page; the next run starts clean (QA F8).
        return json.dumps(dict(error="%s: %s" % (type(err).__name__, err)))
