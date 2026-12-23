"""A pytest plugin that records where the waived computed jumps really go.

    KEYER_JMPR_RECORD=out.json python3 -m pytest -p jmpr_record TESTS...

While TESTS run, every keyersim.Machine records each completed JMPR whose
(address, word) is in WATCH and the address its thread goes to next; at
the end the pairs are written to out.json as {"name": [[pc, target, n]]}.
tools/test_jmpr_waivers.py runs the programs' own tests this way and checks
each target against the set its `; timing:` reason names (D-103: the
checker cannot bound these jumps, so the reason must be kept true by a
test). WATCH comes from KEYER_JMPR_WATCH, JSON {"name": [[pc, word]]}.

SPDX-License-Identifier: Apache-2.0
"""
import collections
import json
import os

import keyersim

_seen = collections.Counter()


def pytest_configure(config):
    watch = {}
    for name, pairs in json.loads(os.environ["KEYER_JMPR_WATCH"]).items():
        for pc, word in pairs:
            watch[(pc, word)] = name
    orig = keyersim.Machine.step

    def step(self):
        own = getattr(self, "_jr_own", None)
        if own is None:
            own = self._jr_own = not self.trace_enabled
            self.trace_enabled = True
        r = orig(self)
        tr = self.trace
        i = 0 if own else min(getattr(self, "_jr_i", 0), len(tr))
        for x in tr[i:]:
            if x.done:
                name = watch.get((x.pc, x.word))
                if name is not None:
                    _seen[(name, x.pc, self.threads[x.tid].pc)] += 1
        if own:
            del tr[:]
        else:
            self._jr_i = len(tr)          # the test traces too: keep its trace, read on from here
        return r

    keyersim.Machine.step = step


def pytest_sessionfinish(session, exitstatus):
    out = collections.defaultdict(list)
    for (name, pc, target), n in sorted(_seen.items()):
        out[name].append([pc, target, n])
    with open(os.environ["KEYER_JMPR_RECORD"], "w") as f:
        json.dump(out, f)
