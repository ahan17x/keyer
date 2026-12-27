; reset_mark.s: the reset mark of a Record-mode recording (FACTORY_LOG FB-051).
; A second tile runs this, started by the same register write as the tile
; under test, so uo3 rises in the first cycles after the start and the AD3's
; recording shows where the chip's time 0 is. uo3 is low from reset.
;
; Host interface: none. It runs until the host stops it.

start:
        LDI     r1, 1
        OUTR    19, r1          ; uo3 high
idle:
        BRA     idle
