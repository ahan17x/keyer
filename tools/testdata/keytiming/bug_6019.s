; timing_fuzz BUG, seed 6019: the checker passes this program (exit 0) and the
; golden model misses a deadline.
; kind count: thread 1, cycle 53, WAITD at line 15 (waitd 1), anchor line 10 (sett  r7), missed (late)
;   24 slots from the anchor observed; checker: 3 slots, budget 7, status ok.
; Reproduce: python3 tools/qa/timing_fuzz.py replay test/qa/timing/bug_6019.s
; fuzz-run: cycles=4000 in_seed=47664462 periods=0:14,1:14 inbox_first=-
        ldi   r3, 5
t1:
        ldw   r7, 14
        sett  r7
        cmpi  r3, 5
        beq   L1
        delay 20
L1:
        waitd 1
        halt
; Copied unchanged from branch qa, test/qa/timing/bug_6019.s (commit e0184d6),
; for tools/test_keytiming_qa.py (BUGS 163). Line numbers above match QA's.
