; Synthetic speaker: a shift register with a latch. The clock idles high;
; 24 bits, LSB first, each put on the data line before the clock falls and
; taken by the receiver when it rises; after the word a short high pulse
; on the latch line. A message is three bytes, least significant first.
.equ SCK, uo2
.equ SER, uo3
.equ RCK, uo4
        set   SCK
loop:   ldi   r4, 3
byte:   pop   r0
        ldi   r2, 8
bit:    shr   r0
        wrc   SER
        clr   SCK
        delay 3
        set   SCK
        delay 1
        djnz  r2, bit
        djnz  r4, byte
        clr   SER
        delay 2
        set   RCK
        delay 4
        clr   RCK
        delay 30
        bra   loop
