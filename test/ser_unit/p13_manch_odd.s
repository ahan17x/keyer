; ser_unit phase 13: Manchester receive at odd T = 3 (SEMANTICS 0.12, 15.9 a
; and b), on pin 11 (ui[3], pair 0), with every bit-boundary edge one cycle
; late (the bench makes each first half-bit T - 1 cycles and each second
; half T + 1, so mid-bit edges stay 2 T apart). Before 0.12 the window
; ended at c + T + (T >> 1) - 1 = c + 3 after a mid-bit edge in cycle c, and
; a boundary edge at c + 4 was taken as the next mid-bit edge; from 0.12 it
; ends at c + 4. The same frame as phase 5; results go to outbox 0.
        ldi    r1, 3
        sett   r1
        ldi    r0, 0x1A         ; Manchester, CRC-32, receiver on, pair 0
        sercfg r0
fh:     setd   255
        serrxt r2
        bcs    fail
        push   r2
        bne    fh
        swap   r2
        push   r2
        set    18
        halt
fail:   set    19
        halt
