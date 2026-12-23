#!/usr/bin/env python3
"""Every timing waiver in fw/*.s at $FW_REV (default origin/fw).

    python3 review/p2/waivers.py           # writes waivers.csv, prints the summary

A waiver is a `; timing: reason` comment (tools/keytiming.py, regex _WAIVE;
DECISIONS D-103) on a WAITD line (it waives WAITS, MARGIN and UNBOUNDED;
LATE only if the reason contains the word "late") or on a JMPR line (it
waives "computed jump, targets not bounded"). The script finds every source
line the timing check's own regex matches, runs the measured commit's
`keytiming.analyse` on the program at its own CLK_HZ and reads the verdict
the report prints for that line, with the blocking instructions the report
names ("waits at"). `cause` groups those: host_pop (POP/POPT: the host's
inbox), host_push (PUSH: the outbox), pin (a pin wait: the other side of the
line), ser (a serializer wait), jmpr (computed jump), none (no blocking
instruction on the path: the waiver covers MARGIN, LATE or an unbounded
loop). A `; timing:` comment on a line whose verdict is ok or period? at
this clock is listed as `unused here` (it may be needed at another clock
or divider).
"""
import collections
import csv
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwlib  # noqa: E402


def main():
    fwlib.tree()
    import keyerasm
    import keytiming
    rows = []
    for name, path in fwlib.programs():
        src = open(path).read()
        src_lines = src.split("\n")
        marked = {}
        for no, raw in enumerate(src_lines, 1):
            m = keytiming._WAIVE.search(raw)
            if m and raw.split(";")[0].strip():
                marked[no] = m.group(1).strip()
        if not marked:
            continue
        words, symbols, listing, lines = keyerasm.assemble_lines(src)
        prog, results = keytiming.analyse(words, lines)
        text, faults = keytiming.report(prog, results, name=name)
        verdict, waits = {}, collections.defaultdict(list)
        cur = None
        for ln in text.split("\n")[1:]:
            m = re.match(r"\s+(JMPR|LATE|WAITS|MARGIN|UNBOUNDED|LIMIT|ok|period\?)( \(waived\))?\s+line (\d+) ", ln)
            if m:
                cur = int(m.group(3))
                # keep the worst verdict if a line is reported twice (JMPR and WAITD differ in kind)
                verdict.setdefault(cur, m.group(1) + (m.group(2) or ""))
                continue
            m = re.match(r"\s+waits at line (\d+) \((.*)\)", ln)
            if m and cur is not None:
                waits[cur].append((int(m.group(1)), m.group(2)))
        for no, reason in sorted(marked.items()):
            code = " ".join(src_lines[no - 1].split(";")[0].split())
            v = verdict.get(no, "not reported")
            ws = waits.get(no, [])
            kinds = set()
            for _, t in ws:
                op = t.split(":")[-1].split()[0].upper()
                kinds.add("host_pop" if op.startswith("POP") else "host_push" if op.startswith("PUSH") else
                          "ser" if op.startswith("SER") else "pin")
            if v.startswith("JMPR"):
                kinds = {"jmpr"}
            cause = "+".join(sorted(kinds)) if kinds else ("none" if "waived" in v else "unused here")
            rows.append([name, no, code, v, cause, "; ".join("%d %s" % w for w in ws), reason, faults])
    with open(os.path.join(fwlib.HERE, "waivers.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["program", "line", "instruction", "verdict", "cause", "waits_at", "reason", "unwaived_faults_in_program"])
        w.writerows(rows)
    print("commit %s: %d waiver lines in %d programs; unwaived faults: %d"
          % (fwlib.rev_sha(), len(rows), len({r[0] for r in rows}), sum({r[0]: r[7] for r in rows}.values())))
    print("by verdict:", dict(collections.Counter(r[3] for r in rows)))
    print("by cause:", dict(collections.Counter(r[4] for r in rows)))
    per = collections.Counter(r[0] for r in rows)
    print("per program:", ", ".join("%s %d" % (k[:-2], v) for k, v in per.most_common()))


if __name__ == "__main__":
    main()
