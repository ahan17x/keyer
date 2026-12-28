# The playground's own Python glue; everything else it runs is the repository's.
# site/playground/index.html runs it in Pyodide, after copying the files of
# files.json into /keyer in the repository's layout, and calls handle() for
# every run. tools/test_quickstart.py runs this same file in the same
# Pyodide (with Deno) and checks that handle() returns what
# `python3 tools/playground.py run ID --json` prints.
# handle_learn() is the "Learn it by listening" box's call
# (tools/playground_learn.py); tools/test_playground_learn.py checks it the
# same way.
# SPDX-License-Identifier: Apache-2.0
import json
import sys

if "/keyer/tools" not in sys.path:
    sys.path.insert(0, "/keyer/tools")

import playground  # noqa: E402
import playground_learn  # noqa: E402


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


def handle_learn(request_json, speaker_json):
    """request: {"op": "show" | "learn" | "replay", "program", "seed"};
    speaker_json: the text of learn/<id>.json."""
    return playground_learn.handle_json(request_json, speaker_json)
