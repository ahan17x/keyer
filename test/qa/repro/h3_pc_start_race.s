        .org 0
t0:     DELAY 100
        START
        HALT
        .org 0x40
old:    SET 18
        HALT
        .org 0x50
new:    SET 19
        HALT
