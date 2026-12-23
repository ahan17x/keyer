"""pytest for the QA session's timing-checker findings T1 and T2 (docs/QA.md
on branch qa; BUGS 162, 163): `keyerasm.py --check-timing` passed two
programs that miss a deadline on the golden model.

- T1 (BUGS 162), tools/testdata/keytiming/bug_5029.s: a computed jump
  `ldi r5, tab8; add r5, r6; jmpr r5` with r6 = input & 3. The checker
  followed the JMPR only to the label loaded into r5, so the entry at
  tab8 + 2 (`delay 20`) was never counted: 9 slots, where the model runs
  28 against a budget of 20.
- T2 (BUGS 163), tools/testdata/keytiming/bug_6019.s: thread 1 starts at
  `t1`, a label thread 0 falls into. The checker did not take `t1` as an
  entry and gave it thread 0's r3 = 5, so it pruned the `delay 20`: 3
  slots, where thread 1 (r3 = 0 at reset) runs 24 against a budget of 7.

QA measured both with tools/qa/timing_fuzz.py (branch qa): late at cycle
3758 (T1, inputs from its seed) and at cycle 53 (T2). Here the model is run
directly, with the inputs that take the long path, and the test checks that
the WAITD's first evaluation comes after its deadline.

The two files are QA's reproducers, unchanged. The other tests are the
edge cases of the new rules (keytiming.py's docstring, "Computed jumps" and
"Entries")."""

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

def test_t1_bug_5029_is_late_on_the_model():
    """r6 & 3 = 2 (uio = 0xFE) jumps to tab8 + 2, the `delay 20`: 28 slots
    from the WAITD to its next evaluation, 56 cycles against one tick of 41
    (the second SETT's period)."""
    src = open(os.path.join(DATA, "bug_5029.s")).read()
    seen = on_model(src, 0, None, 400, ext_uio=0xFE)
    loop = [(n, done, cyc) for pc, n, done, cyc in seen if n == 28]
    assert loop, seen
    n, done, cyc = loop[0]
    assert cyc > 41 and done           # past the deadline: the late WAITD completes at its first evaluation


def test_t1_bug_5029_is_rejected():
    src = open(os.path.join(DATA, "bug_5029.s")).read()
    r, prog, text, faults = check(src)
    w = r[line_of(src, "waitd")]
    # the old checker: 9 slots, status ok, exit 0
    assert (w.slots, w.budget, w.period, w.status) == (28, 20, 41, "LATE") and faults == 1, text
    # every table entry is a target: tab8 .. tab8 + 3
    jmpr = [a for a in prog.code if prog.ins(a)[0].name == "JMPR"][0]
    tab8 = [a for a, name in prog.labels.items() if name == "tab8"][0]
    assert prog.jtargets[jmpr] == (tab8, tab8 + 1, tab8 + 2, tab8 + 3) and not prog.jfault
    assert keyerasm.main([os.path.join(DATA, "bug_5029.s"), "--check-timing"]) == 1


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


# ---------------------------------------------------------------- computed jumps (T1)

TABLE = """
        ldi   r7, 40
        sett  r7
loop:   waitd 1
        inb   r6
        andi  r6, %d
        ldi   r5, tab
        add   r5, r6
        jmpr  r5%s
tab:    bra   e0
        bra   e1
        delay %d
        bra   loop
e0:     bra   loop
e1:     nop
        bra   loop
"""


def test_bounded_table_on_time_passes():
    """The mask bounds r6 to 0..3: the targets are tab .. tab + 3, and the
    longest (tab + 2: DELAY, BRA) is counted. 20 slots fit in 20."""
    src = TABLE % (3, "", 12)
    r, prog, text, faults = check(src)
    w = r[line_of(src, "loop:")]
    # INB ANDI LDI ADD JMPR (5) + DELAY 12 (13) + BRA (1) + the WAITD (1)
    assert (w.slots, w.budget, w.status) == (20, 20, "ok") and faults == 0, text
    assert "1 computed jump, 0 not bounded" in text
    src = TABLE % (3, "", 13)
    assert check(src)[0][line_of(src, "loop:")].status == "LATE"


def test_unbounded_computed_jump_fails_and_a_reason_waives_it():
    """Without the mask r6 can be any input byte: the JMPR's targets are not
    bounded, which is a fault of its own; a `; timing:` reason on the JMPR
    line waives it, and the JMPR is then followed to the labels loaded into
    its register (here: tab)."""
    src = (TABLE % (3, "", 2)).replace("        andi  r6, 3\n", "")
    r, prog, text, faults = check(src)
    assert faults == 1 and "JMPR               line 8 (jmpr r5): computed jump, targets not bounded" in text, text
    assert "from the entry address 0 (line 2): r5 may hold any value" in text
    assert "followed to: line 9" in text and "(1 computed jump, 1 not bounded)" in text
    src = (TABLE % (3, "          ; timing: the input is 0..3 by the board's wiring", 2)).replace("        andi  r6, 3\n", "")
    r, prog, text, faults = check(src)
    assert faults == 0 and "JMPR (waived)" in text and "waiver: the input is 0..3" in text, text


def test_a_mask_wider_than_the_table_fails():
    """r6 & 7 reaches tab + 4 .. tab + 7, past the table: words of the
    program (e0, e1, ..., a HALT), so they are followed; r6 & 15 reaches
    past the end of the program, so the jump is not bounded."""
    src = TABLE % (7, "", 2) + "        halt\n"
    r, prog, text, faults = check(src)
    jmpr = [a for a in prog.code if prog.ins(a)[0].name == "JMPR"][0]
    tab = [a for a, n in prog.labels.items() if n == "tab"][0]
    assert prog.jtargets[jmpr] == tuple(range(tab, tab + 8)) and faults == 0, text
    src = TABLE % (15, "", 2) + "        halt\n"
    r, prog, text, faults = check(src)
    assert faults == 1 and "r5 may jump to address %d, which is not an instruction of the program" % (tab + 8) in text, text


def test_a_constant_jump_outside_the_program_fails():
    r, prog, text, faults = check("""
        ldi   r1, 100
        sett  r1
        waitd 1
        ldi   r2, 200
        jmpr  r2
    """)
    assert faults == 1 and "r2 may jump to address 200, which is not an instruction of the program" in text, text


def test_compare_bounds_a_table_index():
    """fw/morse.s's chain: CMPI r0, n then BCC narrows r0 to 0..n-1 on the
    path into the JMPR."""
    src = """
        ldi   r7, 100
        sett  r7
loop:   waitd 1
        pop   r0
        cmpi  r0, 3
        bcc   loop
        ldi   r3, chain
        add   r3, r0
        jmpr  r3
chain:  nop
        nop
        nop
        bra   loop
"""
    r, prog, text, faults = check(src)
    jmpr = [a for a in prog.code if prog.ins(a)[0].name == "JMPR"][0]
    chain = [a for a, n in prog.labels.items() if n == "chain"][0]
    assert prog.jtargets[jmpr] == (chain, chain + 1, chain + 2) and faults == 1   # POP: WAITS
    # a write to the compared register between CMPI and the branch ends the bound
    src2 = src.replace("        bcc   loop\n", "        pop   r0\n        bcc   loop\n")
    assert "r3 may hold any value" in check(src2)[2]


def test_a_routine_that_saves_lr_returns_to_its_callers():
    """RDLR / JMPR around a nested CALL (fw/jtag_stm32.s's irscan, nav and
    clk): `mid` is called from `outer` and from the main line, where r4 is
    an input. Merged at `leaf`'s return, mid's JMPR would return to both
    callers and bring r4 = any value back into `outer`; kept apart by the
    LR that RDLR saved, each JMPR returns to its own callers."""
    src = """
        ldi   r7, 100
        sett  r7
        waitd 1
        call  outer
        waitd 1             ; line 6
        inb   r4
        call  mid
        waitd 1             ; line 9
        halt
outer:  rdlr  r4
        call  mid
        jmpr  r4            ; line 13
mid:    rdlr  r7
        call  leaf
        jmpr  r7            ; line 16
leaf:   ret
"""
    r, prog, text, faults = check(src)
    jm = {prog.line[a]: [prog.line[t] for t in prog.jtargets[a]] for a in prog.code if prog.ins(a)[0].name == "JMPR"}
    assert jm == {13: [6], 16: [9, 13]} and faults == 0, text
    # CALL RDLR CALL RDLR CALL RET JMPR JMPR, then the WAITD; INB CALL RDLR CALL RET JMPR, then the WAITD
    assert (r[6].slots, r[9].slots) == (9, 7), text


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
