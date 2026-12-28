; nmea0183.s: the serial port of a GPS receiver speaking NMEA 0183, 9600 8N1.
;
; Keyer listens to NMEA input messages on RX, checks the checksum of each
; $PSRF message, reports the message and a verdict to the host, and answers
; each accepted query (message 103, mode 01) with one $GP sentence on TX.
;
; Pins   RX = ui3 (pin 11), input, idle high
;        TX = uo5 (pin 21), output, idle high (high from the first slot on)
;
; Host   Start thread 0 at address 0; thread 1 is not used.
;        Outbox 0: for each $PSRF message the characters after $PSRF and
;          before the '*' (or the CR), then one verdict byte after its LF:
;          0x80 accepted, 0x81 checksum wrong or missing, 0x82 message 103
;          with a parameter out of range.
;        Inbox 0: for each query in turn the data of its sentence (what
;          stands after "$GPxxx,"), ended by 0x0D. A refused message takes
;          none.
;
; Limits Half duplex: RX is not read while a reply is owed or sent. The host
;        must empty the outbox and have the data ready; with an empty inbox
;        a reply stalls between two characters. The parser starts anew at a
;        $PSRF that comes before the CR LF of the message before it, which
;        then gets no verdict; a '$' elsewhere in a message makes it wrong.
;        A bit is 2 * HALF cycles; checked at CLK_HZ from 2.4 MHz to 60 MHz.
;
; Facts (TASK.md): KR7.1 to KR7.3 character form and rate; KR7.5 $PSRF;
;        KR7.6 to KR7.9 message, checksum, length; KR7.10, KR7.10a refused
;        messages get no reply; KR7.11, KR7.12 message 103 and its table;
;        KR7.13 sentence without checksum; KR7.14, KR7.15 examples; KR7.17
;        character form on TX.
;
; Registers
;   r0 character            r1 scratch, bit count
;   r2 checksum             r3 field number; 0x80 and up: not message 103
;   r4 flags (below)        r5 value of the field; hex digit; letters
;   r6 return address       r7 half a bit in cycles

.equ CLK_HZ, 60000000
.equ BAUD, 9600
.equ HALF, (CLK_HZ + BAUD) / (2 * BAUD)
.assert HALF >= 125, "CLK_HZ below 2.4 MHz: too few slots in a bit"
.assert HALF <= 65535, "CLK_HZ too high for the 16-bit timer"

.equ RX, ui3
.equ TX, uo5
.equ CR, 13
.equ LF, 10

; r4: bits 2:0 the sentence (00 to 05, and 6 for 08)
.equ F_CKSUM, 0x10          ; cc = 01
.equ F_QUERY, 0x20          ; mode 01
.equ F_RANGE, 0x40          ; a parameter is out of range
.equ F_BAD, 0x80            ; checksum wrong or missing

        set   TX
        ldw   r7, HALF

; ---- outside a message: only '$' counts
idle:   call  getc
idle0:  cmpi  r0, '$'
        bne   idle
        call  match                 ; comes back only if it is not $PSRF
        bra   idle0

; ---- after a '$': read "PSRF". All there: a new message begins at `body`.
; Else return with the character that did not fit in r0 and the number of
; those that did in r5.
match:  rdlr  r6
        ldi   r5, 0
        call  getc
        cmpi  r0, 'P'
        bne   mret
        inc   r5
        call  getc
        cmpi  r0, 'S'
        bne   mret
        inc   r5
        call  getc
        cmpi  r0, 'R'
        bne   mret
        inc   r5
        call  getc
        cmpi  r0, 'F'
        beq   msg
mret:   jmpr  r6

msg:    ldi   r2, 'P' ^ 'S' ^ 'R' ^ 'F'
        ldi   r3, 0
        ldi   r4, 0
        ldi   r5, 0

; ---- from the message id to the '*'
body:   call  getc
body0:  cmpi  r0, '$'
        beq   dollar
        cmpi  r0, '*'
        beq   star
        cmpi  r0, CR
        beq   wrong                 ; no '*': no checksum
        push  r0
        xor   r2, r0
        cmpi  r0, ','
        beq   comma
        shl   r5                    ; r5 = 16 * r5 + digit
        shl   r5
        shl   r5
        shl   r5
        addi  r0, -'0'
        add   r5, r0
        bra   body
comma:  call  field
        bra   body

; A '$' in the message: a new message if PSRF follows, else a wrong
; character of this one, reported with what followed it.
dollar: call  match
        ori   r4, F_BAD
        ldi   r1, '$'
        push  r1
        ldi   r1, 'P'
        dec   r5
        bcs   body0
        push  r1
        ldi   r1, 'S'
        dec   r5
        bcs   body0
        push  r1
        ldi   r1, 'R'
        dec   r5
        bcs   body0
        push  r1
        bra   body0

; ---- the checksum, CR and LF
star:   call  field
        call  hexhi
        call  getc
        cmp   r0, r5
        bne   wrong
        call  hexlo
        call  getc
        cmp   r0, r5
        bne   wrong
        call  getc
        cmpi  r0, CR
        bne   wrong
        call  getc
        cmpi  r0, LF
        beq   verdict

; ---- a wrong message: skip to its CR LF
wrong:  ori   r4, F_BAD
skip0:  cmpi  r0, '$'
        beq   skipd
        cmpi  r0, CR
        beq   skipcr
        call  getc
        bra   skip0
skipd:  call  match
        bra   skip0
skipcr: call  getc
        cmpi  r0, LF
        bne   skip0

; ---- CR LF has come
verdict:
        wt1   RX                    ; the LF's stop bit
        ldi   r1, 0x81
        cmpi  r4, F_BAD             ; flags from the highest down
        bcc   say
        cmpi  r3, 0x80
        bcc   accept                ; not message 103
        ldi   r1, 0x82
        cmpi  r3, 5                 ; the id and four fields
        bne   say
        cmpi  r4, F_RANGE
        bcc   say
        cmpi  r4, F_QUERY
        bcc   reply
accept: ldi   r1, 0x80
say:    push  r1
        jmp   idle

; ---- the reply to a query
reply:  ldi   r1, 0x80
        push  r1
        sett  r7                    ; let the stop bit pass
        waitd 2
        ldi   r0, '$'
        call  putc
        ldi   r2, 0
        ldi   r0, 'G'
        call  putx
        ldi   r0, 'P'
        call  putx
; three letters, five bits each, the first one lowest
        mov   r1, r4
        andi  r1, 7
        ldw   r5, ('G' & 31) | ('G' & 31) << 5 | ('A' & 31) << 10
        beq   letter
        ldw   r5, ('G' & 31) | ('L' & 31) << 5 | ('L' & 31) << 10
        dec   r1
        beq   letter
        ldw   r5, ('G' & 31) | ('S' & 31) << 5 | ('A' & 31) << 10
        dec   r1
        beq   letter
        ldw   r5, ('G' & 31) | ('S' & 31) << 5 | ('V' & 31) << 10
        dec   r1
        beq   letter
        ldw   r5, ('R' & 31) | ('M' & 31) << 5 | ('C' & 31) << 10
        dec   r1
        beq   letter
        ldw   r5, ('V' & 31) | ('T' & 31) << 5 | ('G' & 31) << 10
        dec   r1
        beq   letter
        ldw   r5, ('Z' & 31) | ('D' & 31) << 5 | ('A' & 31) << 10
letter: mov   r0, r5
        andi  r0, 31
        ori   r0, 64
        call  putx
        shr   r5
        shr   r5
        shr   r5
        shr   r5
        shr   r5
        bne   letter
        ldi   r0, ','
data:   call  putx
        pop   r0
        cmpi  r0, CR
        bne   data
        mov   r0, r4
        andi  r0, F_CKSUM
        beq   crlf
        ldi   r0, '*'
        call  putc
        call  hexhi
        mov   r0, r5
        call  putc
        call  hexlo
        mov   r0, r5
        call  putc
crlf:   ldi   r0, CR
        call  putc
        ldi   r0, LF
        call  putc
        jmp   idle

; ---- r5 = a digit of the checksum in r2 (7 bits) as a character
hexhi:  mov   r5, r2
        shr   r5
        shr   r5
        shr   r5
        shr   r5
        andi  r5, 7                 ; high digit 0 to 7: bit 7 is not in it
        bra   hex
hexlo:  mov   r5, r2
        andi  r5, 15
hex:    addi  r5, '0'
        cmpi  r5, '9' + 1
        bcs   hexret
        addi  r5, 'A' - '9' - 1
hexret: ret

; ---- field r3 has ended with value r5 (digits as hexadecimal)
field:  mov   r1, r3
        bne   fmm
        ldw   r1, 0x103
        cmp   r5, r1
        beq   fend
        ldi   r3, 0x7F              ; (0x80 below) another id: nothing more to check
        bra   fend
fmm:    dec   r1
        bne   foo
        cmpi  r5, 6
        bcs   fmmok
        cmpi  r5, 8
        bne   frange
        ldi   r5, 6
fmmok:  or    r4, r5
        bra   fend
foo:    dec   r1
        bne   frr
        shr   r5                    ; 0 or 1: nothing left, the value in C
        bne   frange
        bcc   fend
        ori   r4, F_QUERY
        bra   fend
frr:    dec   r1
        beq   fend                  ; the rate is never out of range
        dec   r1
        bne   fend
        shr   r5                    ; 0 or 1: nothing left, the value in C
        bne   frange
        bcc   fend
        ori   r4, F_CKSUM
        bra   fend
frange: ori   r4, F_RANGE
fend:   inc   r3
        ldi   r5, 0
        ret

; ---- r0 = the next character on RX. Returns in the middle of its bit 7,
; so the caller has the rest of it and the stop bit (1.3 bits at least).
getc:   wt1   RX
start:  wt0   RX
        sett  r7
        waitd 1                     ; the middle of the start bit
        bp1   RX, start             ; high again: a glitch
        ldi   r1, 8
gbit:   waitd 2
        rdc   RX
        rcr   r0
        djnz  r1, gbit
        swap  r0
        andi  r0, 0xFF
        ret

; ---- send r0 on TX; putx also takes it into the checksum
putx:   xor   r2, r0
putc:   sett  r7
        clr   TX
        ldi   r1, 8
pbit:   waitd 2
        shr   r0
        wrc   TX
        djnz  r1, pbit
        waitd 2
        nop                         ; the stop bit's edge as late as the others
        set   TX
        waitd 2
        ret
