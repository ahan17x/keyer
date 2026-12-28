; red team 09: when does a thread started by START first execute (SEMANTICS 9 vs 2.1)
        .org 0
        set  18             ; slot s: uo[2] = 1 from s + 1 (pin 18, capture group 4)
        start               ; slot s + 2: thread 1 runs from the end of s + 2
        halt
        .org 16
        set  19             ; thread 1's first instruction: uo[3] = 1
        clr  18
        clr  19
        halt
