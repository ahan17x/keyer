; timing_fuzz BUG, seed 5029: the checker passes this program (exit 0) and the
; golden model misses a deadline.
; kind count: thread 0, cycle 1010, WAITD at line 12 (waitd 1), anchor line 12 (waitd 1), missed (late)
;   28 slots from the anchor observed; checker: 9 slots, budget 20, status ok.
; Reproduce: python3 tools/qa/timing_fuzz.py replay test/qa/timing/bug_5029.s
; fuzz-run: cycles=4000 in_seed=39824652 periods=0:20,1:41 inbox_first=-
        ldw   r7, 20
        sett  r7
        ldw   r7, 41
        sett  r7
bloop:
        waitd 1
        inb   r6
        andi  r6, 3
        ldi   r5, tab8
        add   r5, r6
        jmpr  r5
tab8:
        bra   case10
case10:
        bra   L9
        delay 20
L9:
        bra   bloop
; Copied unchanged from branch qa, test/qa/timing/bug_5029.s (commit e0184d6),
; for tools/test_keytiming_qa.py (BUGS 162). Line numbers above match QA's.
