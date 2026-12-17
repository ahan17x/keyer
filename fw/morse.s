; morse.s: International Morse keyer (Rec. ITU-R M.1677-1) for Keyer, task 38.
;
; What it does. Thread 0 takes text and speed bytes from its inbox and keys
; the text in Morse code on one line: dot 1 u, dash 3 u, 1 u between the
; elements of a character, 3 u between characters, 7 u between words
; (K38.1 to K38.7), u = 1200/WPM ms (PARIS, K38.8, unverified). Speed from
; reset is 20 WPM. Letters in either case key the same.
;
; Pins. uo5 (pin 21), output: high = key down (a mark). It is written only
; with SET at the start of a mark and CLR at its end, so it is 0 from reset
; to the first mark and after the last (K38.11). No other pin is used.
;
; Host interface. Thread 0's inbox only (the outbox is not used):
;   0x80 + WPM (WPM 5 to 60, 0x85 to 0xBC): speed for the characters after it
;   'A'-'Z', 'a'-'z', '0'-'9', the 13 signs . , : ? ' - / ( ) " = + @
;   0x20 between words: the gap between the two words is 7 u in all.
; The next byte is taken (POPNB) and looked up right after a character's
; last mark ends, inside the 3 u (or 7 u) gap, so the gap is exact. If the
; inbox is empty then, the line stays low and the firmware waits (POP) for
; more text; keying then restarts on a new timer grid. A speed byte in the
; middle of a stream is obeyed, but the gap before the next character is
; then not exact. Any other byte, and a space with no character after it,
; is dropped (the firmware goes back to waiting for text).
;
; Timing. Every interval is a whole number of units on the thread timer's
; grid: a unit is N ticks of P cycles, with N fixed per clock
; (N = ceil(u at 5 WPM / 65535), so P fits the 16-bit timer: N = 220 at
; 60 MHz, 184 at 50 MHz, 1 at 250, 100 and 50 kHz) and P = floor(D / WPM),
; D = CLK_HZ * 1.2 / N, computed by a 20-step division when the speed is
; set. Each SET and CLR is the second slot after the WAITD that ends the
; interval before it (the first mark: the third slot after the SETT that
; starts the grid, whose ticks count from the slot after it), so marks and
; spaces are exact to 2 cycles; the lookup of the next character (at most
; 88 slots, --check-timing) is done before the gap's first
; WAITD. P truncation makes u at most 1 cycle per tick short of nominal
; (worst 0.1 % at 50 kHz and 60 WPM, P = 1000).
;
; Limits. WPM 5 to 60 (a smaller WPM overflows P). CLK_HZ up to about 69 MHz
; (N <= 255, asserted). The lookup must fit in one unit: N*P/2 slots is at
; least 500 at every clock and speed named in TASK.md (50 kHz, 60 WPM).
; The first mark starts within about 400 slots of thread 0's start (two
; divisions when the first byte is a speed byte): 15.7 ms at 50 kHz
; (measured), under the 50 ms of TASK.md.
;
; TASK.md facts relied on: K38.1-K38.3 (code table), K38.4-K38.7 (element
; and gap lengths), K38.8 (u = 1200/WPM ms, unverified), K38.11 (line low
; before the first mark). K38.9, K38.10, K38.12, K38.13 and K38.15 are the
; judge's tolerances and decoder and need nothing here.

        .equ  CLK_HZ, 60000000
        .equ  U5, CLK_HZ * 6 / 25           ; cycles in a unit at 5 WPM
        .equ  N, (U5 + 65534) / 65535       ; timer ticks per unit
        .equ  D, CLK_HZ * 6 / (5 * N)       ; P * WPM: tick period at 1 WPM
        .equ  DH, D >> 4                    ; D << 12, high word
        .equ  DL, (D & 15) << 12            ; D << 12, low word
        .assert N <= 255, "CLK_HZ too high: a unit is more than 255 ticks"
        .assert D < 1048576, "CLK_HZ too high for the 20-step division"
        .equ  KEY, uo5

; r0 byte, r1 code, r2 units left, r3 scratch, r4 P, r5 WPM, r6 remainder,
; r7 division count (r1 to r3 are also scratch in the division).
; A code byte holds the elements first-sent in bit 0 (1 = dash, 0 = dot)
; with a 1 above the last one; 0 = not a sign.

reset:  ldi   r5, 20                ; 20 WPM from reset
speed:  ldw   r3, DH                ; r3:r4 = D << 12
        ldw   r4, DL
        ldi   r6, 0
        ldi   r7, 20
div:    shl   r4                    ; restoring division of r3:r4 by r5:
        rcl   r3                    ; next dividend bit into the remainder r6
        rcl   r6
        mov   r2, r6
        sub   r2, r5                ; C = borrow = NOT this quotient bit
        bcs   div1
        mov   r6, r2                ; (MOV leaves C alone)
div1:   rcl   r1                    ; r1 collects the inverted quotient bits
        djnz  r7, div
        not   r1
        mov   r4, r1                ; r4 = P = D / WPM (low 16 bits)
idle:   pop   r0                    ; wait for text (line low)
        cmpi  r0, 0x80
        bcs   text
spdb:   andi  r0, 0x7F              ; 0x80 + WPM
        mov   r5, r0
        bra   speed
text:   call  lookup
        cmpi  r1, 2
        bcs   idle                  ; not a sign
        sett  r4                    ; start the grid: its first tick is P cycles
        nop                         ; after the slot that follows the SETT, so
        bra   elem                  ; SET comes 2 slots after that, as after a WAITD

gap:    waitd N                     ; one unit of key-up
        djnz  r2, gap
elem:   set   KEY                   ; mark starts: second slot after the WAITD
        ldi   r2, 1
        shr   r1                    ; C = this element (1 = dash)
        bcc   mark
        ldi   r2, 3
mark:   waitd N                     ; one unit of key-down
        djnz  r2, mark
        clr   KEY                   ; mark ends: second slot after the WAITD
        ldi   r2, 1
        cmpi  r1, 1
        bne   gap                   ; more elements: 1 u
        ldi   r2, 3                 ; character done: 3 u, fetched meanwhile
        popnb r0
        bcc   idle                  ; inbox empty: stop keying
        cmpi  r0, 0x20
        bne   next
        ldi   r2, 7                 ; a space: 7 u in all
        popnb r0
        bcc   idle
next:   cmpi  r0, 0x80
        bcc   spdb                  ; a speed byte in mid-stream
        call  lookup
        cmpi  r1, 2
        bcs   idle                  ; not a sign
        bra   gap

; r0 = ASCII byte -> r1 = code (0: not a sign). Uses r3.
lookup: ldi   r1, 0
        cmpi  r0, 0x61
        bcs   upper
        addi  r0, -32               ; lower case to upper
upper:  addi  r0, -0x22             ; index from '"'
        cmpi  r0, 57
        bcc   none
        ldi   r3, table
        add   r3, r0
        jmpr  r3                    ; enter the chain: XOR of entries i..56
none:   ret
; Entry i is code(i) ^ code(i+1); running from entry i to the end leaves
; code(i) in r1.
table:
        xori  r1, 0x52          ; "  .-..-.
        xori  r1, 0x00          ; #  (not a sign: 0)
        xori  r1, 0x00          ; $  (not a sign: 0)
        xori  r1, 0x00          ; %  (not a sign: 0)
        xori  r1, 0x5E          ; &  (not a sign: 0)
        xori  r1, 0x73          ; '  .----.
        xori  r1, 0x40          ; (  -.--.
        xori  r1, 0x6D          ; )  -.--.-
        xori  r1, 0x2A          ; *  (not a sign: 0)
        xori  r1, 0x59          ; +  .-.-.
        xori  r1, 0x12          ; ,  --..--
        xori  r1, 0x0B          ; -  -....-
        xori  r1, 0x43          ; .  .-.-.-
        xori  r1, 0x16          ; /  -..-.
        xori  r1, 0x01          ; 0  -----
        xori  r1, 0x02          ; 1  .----
        xori  r1, 0x04          ; 2  ..---
        xori  r1, 0x08          ; 3  ...--
        xori  r1, 0x10          ; 4  ....-
        xori  r1, 0x01          ; 5  .....
        xori  r1, 0x02          ; 6  -....
        xori  r1, 0x04          ; 7  --...
        xori  r1, 0x08          ; 8  ---..
        xori  r1, 0x68          ; 9  ----.
        xori  r1, 0x47          ; :  ---...
        xori  r1, 0x00          ; ;  (not a sign: 0)
        xori  r1, 0x31          ; <  (not a sign: 0)
        xori  r1, 0x31          ; =  -...-
        xori  r1, 0x4C          ; >  (not a sign: 0)
        xori  r1, 0x1A          ; ?  ..--..
        xori  r1, 0x50          ; @  .--.-.
        xori  r1, 0x17          ; A  .-
        xori  r1, 0x04          ; B  -...
        xori  r1, 0x1C          ; C  -.-.
        xori  r1, 0x0B          ; D  -..
        xori  r1, 0x16          ; E  .
        xori  r1, 0x1F          ; F  ..-.
        xori  r1, 0x1B          ; G  --.
        xori  r1, 0x14          ; H  ....
        xori  r1, 0x1A          ; I  ..
        xori  r1, 0x13          ; J  .---
        xori  r1, 0x1F          ; K  -.-
        xori  r1, 0x15          ; L  .-..
        xori  r1, 0x02          ; M  --
        xori  r1, 0x0A          ; N  -.
        xori  r1, 0x19          ; O  ---
        xori  r1, 0x0D          ; P  .--.
        xori  r1, 0x11          ; Q  --.-
        xori  r1, 0x02          ; R  .-.
        xori  r1, 0x0B          ; S  ...
        xori  r1, 0x0F          ; T  -
        xori  r1, 0x14          ; U  ..-
        xori  r1, 0x16          ; V  ...-
        xori  r1, 0x17          ; W  .--
        xori  r1, 0x04          ; X  -..-
        xori  r1, 0x0E          ; Y  -.--
        xori  r1, 0x13          ; Z  --..
        ret
