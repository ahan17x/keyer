; red team 07: PC wrap and JMPR on a 256-word tile (keyer-s0 SEMANTICS 2.4)
        .org 0
        halt                ; reached by fall-through from word 255
        .org 0xF0
        ldi  r1, 0xAA
        push r1
        ldi  r0, 0xFE
        ldih r0, 0x01       ; r0 = 0x01FE: JMPR takes rs[7:0] = 0xFE
        jmpr r0
        ldi  r1, 0x55       ; skipped
        push r1
        .org 0xFE
        ldi  r1, 0xBB
        push r1             ; word 255; next PC is 0 (mod 256)
