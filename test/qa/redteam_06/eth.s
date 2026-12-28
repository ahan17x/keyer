; red team 06: SEMANTICS 15.9 firmware recipe, thread 0
        .org 0
        OEN 0
        OEN 1                 ; pair driven low: mode 2 idle (15.3)
        LDI r0, 3
        SETT r0               ; T = 3
        LDI r1, 0x1A          ; mode 2, crc32, rxen, k = 0
        SERCFG r1
        LDI r2, 1
        CAPC r2               ; ARM
        SERRX r3              ; frame end: status word
        PUSH r3
        SWAP r3
        PUSH r3
wcap:   RDS r4
        ANDI r4, 0x80
        BNE wcap
        SERI 0x55
        SERI 0x55
        SERI 0x55
        SERI 0x55
        SERI 0x55
        SERI 0x55
        SERI 0x55
        SERI 0xD5
        LDI r2, 4
        CAPC r2               ; START
        SERWT
        HALT
