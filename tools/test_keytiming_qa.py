"""pytest for the QA session's timing-checker finding T2 (docs/QA.md on
branch qa; BUGS 163): `keyerasm.py --check-timing` passed a program that
misses a deadline on the golden model.

- T2 (BUGS 163), tools/testdata/keytiming/bug_6019.s: thread 1 starts at
  `t1`, a label thread 0 falls into. The checker did not take `t1` as an
  entry and gave it thread 0's r3 = 5, so it pruned the `delay 20`: 3
  slots, where thread 1 (r3 = 0 at reset) runs 24 against a budget of 7.

QA measured it with tools/qa/timing_fuzz.py (branch qa): late at cycle 53.
Here the model is run directly and the test checks that the WAITD's first
evaluation comes after its deadline.

The file is QA's reproducer, unchanged. The other tests are the edge cases
of the new rule (keytiming.py's docstring, "Entries")."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
import keyersim  # noqa: E402
import keytiming as kt  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata", "keytiming")


def check(src):
    """({source line of the WAITD: its worst Result}, the program, the report text, faults)."""
    words, _, _, lines = keyerasm.assemble_lines(src)
    prog, results = kt.analyse(words, lines)
    text, faults = kt.report(prog, results, verbose=True)
    return {prog.line[r.waitd]: r for r in kt.worst(results) if r.waitd is not None}, prog, text, faults


def line_of(src, text):
    """Source line number (from 1) of the first line that starts with `text` after its indent."""
    for i, ln in enumerate(src.splitlines(), 1):
        if ln.strip().startswith(text):
            return i
    raise AssertionError(text)


def on_model(src, tid, start, cycles, ext_uio=0xFF):
    """Run one thread of the golden model from label `start` (None: word 0).
    For every first evaluation of a WAITD: (pc, slots since the previous
    deadline instruction completed, whether that evaluation completed at
    once, cycles since that completion)."""
    words, syms, _, _ = keyerasm.assemble_lines(src)
    m = keyersim.Machine(trace=True)
    m.load(keyerasm.to_list(words))
    m.ext_uio = ext_uio
    if start is not None:
        assert m.host_set_pc(tid, syms[start])
    m.host_run(tid, True)
    m.run(cycles)
    out, anchor, waiting = [], None, None
    for rec in m.trace:
        if rec.tid != tid:
            continue
        ins, _ = isa.decode(rec.word)
        name = ins.name if ins else None
        if name == "WAITD" and anchor is not None and waiting != rec.pc:
            out.append((rec.pc, (rec.cycle - anchor) // 2, rec.done, rec.cycle - anchor))
            waiting = rec.pc
        if name in kt.ANCHORS and rec.done:
            anchor, waiting = rec.cycle, None
    return out


# ---------------------------------------------------------------- QA's reproducers

def test_t2_bug_6019_is_late_on_the_model():
    """Thread 1 from t1 with r3 = 0 (reset): CMPI fails, `delay 20` runs: 24
    slots from the SETT to the WAITD, 48 cycles against one tick of 14."""
    src = open(os.path.join(DATA, "bug_6019.s")).read()
    seen = on_model(src, 1, "t1", 100)
    assert [(n, done) for _, n, done, _ in seen] == [(24, True)], seen
    assert seen[0][3] > 14


def test_t2_bug_6019_is_rejected():
    src = open(os.path.join(DATA, "bug_6019.s")).read()
    r, prog, text, faults = check(src)
    w = r[line_of(src, "waitd")]
    # the old checker: 3 slots, status ok, exit 0 (t1 had thread 0's r3 = 5)
    assert (w.slots, w.budget, w.status) == (24, 7, "LATE") and faults == 1, text
    t1 = [a for a, name in prog.labels.items() if name == "t1"][0]
    assert t1 in kt.entries(prog)
    assert keyerasm.main([os.path.join(DATA, "bug_6019.s"), "--check-timing"]) == 1


# ---------------------------------------------------------------- entries (T2)

def test_a_label_fallen_into_is_an_entry_with_unknown_registers():
    src = open(os.path.join(DATA, "bug_6019.s")).read()
    r, prog, text, faults = check(src)
    names = {prog.labels.get(e) for e in kt.entries(prog)}
    assert names == {None, "t1"}             # word 0 (no label) and t1; L1 is referenced
    at = kt.constants(prog, kt.return_sites(prog), [[a for a, n in prog.labels.items() if n == "t1"][0]])
    cmpi = [a for a in prog.code if prog.ins(a)[0].name == "CMPI"][0]
    assert at[cmpi].regs[3] is None          # not thread 0's 5


def test_each_entry_is_analysed_on_its_own():
    """Word 0 sets the period and falls into `more`, an entry of its own
    with the period not known. A meet over the two entries would not know
    the period at the anchor on line 4 either, and would report the late
    WAITD as `period?`, which is not a fault. Each entry on its own: LATE
    from word 0, `period?` from `more`, and the report shows the worse."""
    src = """
        ldi   r7, 6
        sett  r7
more:   waitd 1             ; line 4: the anchor
        nop
        nop
        nop
        waitd 1             ; line 8: 4 slots after line 4, budget 3
        halt
"""
    r, prog, text, faults = check(src)
    assert (r[8].slots, r[8].budget, r[8].status) == (4, 3, "LATE") and faults == 1, text
    src = src.replace("ldi   r7, 6", "ldi   r7, 10")
    r, prog, text, faults = check(src)
    # on time from word 0 (4 of 5); from `more` the period is not known
    assert (r[8].slots, r[8].status, r[8].need) == (4, "period?", 8) and faults == 0, text
