; xfp.s: Keyer as an XFP optical module's management interface (T2-35).
;
; What it does. Keyer is an I2C target at 1010000x (A0h write, A1h read;
; KT35.2, KT35.3). It ACKs the address byte when its top 7 bits are
; 1010000 (either R/W) and every byte written after it; the first written
; byte is the offset and sets the address counter (random read, KT35.9).
; A read (A1h) sends bytes from the counter, adding 1 per byte (KT35.8),
; until the host NACKs (then SDA is released and the bus ignored until the
; next START). Any other address is not ACKed and the bus is ignored until
; the next START; nothing is taken from the inbox. START and STOP are
; recognised on every received bit (KT35.16), so a repeated START after the
; offset begins a new address byte. No PEC/CRC-8 (KT35.15).
;
; Content (KT35.10-KT35.13). The 256-byte map is not held: the host streams
; it into thread 0's inbox in read order without bytes 191 and 223. The byte
; at address a is the next inbox byte, except a = 191 (CC_BASE, low 8 bits
; of the sum of the bytes sent at 128-190, KT35.12) and a = 223 (CC_EXT,
; low 8 bits of the sum of the bytes sent at 192-222, KT35.13), which the
; firmware computes: the running sum restarts with the byte sent at 128 and
; with the byte sent at 192.
;
; Pins. SCL = uio4, SDA = uio5, both open drain (OD), only ever pulled low
; or released (KT35.1). Nothing is pulled before the first START. ui and uo
; pins are unused.
;
; Host interface. Thread 0 runs alone from address 0. INBOX0: the map's
; bytes in read order without 191 and 223. The outbox and thread 1 are
; unused.
;
; Timing (KT35.4, KT35.5, KT35.6, KT35.7, KT35.17-KT35.20). Edge driven: SDA
; changes a few slots after SCL is seen low (worst path, the ACK of the
; address byte, about 13 slots plus 6 cycles of synchroniser and polling,
; 0.53 us at 50 MHz; tVD;DAT 0.9 us) and so at least 0.8 us before SCL
; rises (tLOW >= 1.4 us; tSU;DAT 250 ns). SCL is stretched only if the inbox
; is empty when a data byte is due: SCL is held low after the host pulled it
; low, until the byte arrives (one every 64 cycles from the host), then SDA
; is set and SCL released SU_SLOTS + 2 slots (>= 400 ns) later. No timer
; and no WAITD: all waits are on pin levels.
;
; Limits. CLK_HZ from 32 MHz up (the 0.9 us data-valid limit at the address
; ACK). Writes past the offset are ACKed and discarded. The address counter
; wraps from 255 to 0.
;
; Facts relied on: KT35.1-KT35.10, KT35.12, KT35.13, KT35.15-KT35.20.

        .equ CLK_HZ, 60000000
        .equ SCL, 4
        .equ SDA, 5
        .equ SU_SLOTS, CLK_HZ / 5000000     ; DELAY count: (SU_SLOTS + 2) slots >= 400 ns of SDA set-up before a stretched SCL is released
        .assert CLK_HZ >= 32000000, "SDA data valid (0.9 us after SCL falls) needs CLK_HZ >= 32 MHz"
        .assert SU_SLOTS <= 255, "DELAY count out of range"

; registers: r1 byte / shift register, r2 bit count, r3 received bit,
;            r0 scratch, r5 address counter, r6 check-code sum

        od    SCL                 ; open drain, released (KT35.1)
        od    SDA
        ldi   r5, 0
        ldi   r6, 0

; ---- ignore the bus until a START: SDA falls while SCL is high
idle:   wtf   SDA
        bp1   SCL, start
        bra   idle

; ---- START (or repeated START) seen: receive the address byte
start:  wt0   SCL
        call  rxbyte
        mov   r0, r1
        andi  r0, 0xFE
        cmpi  r0, 0xA0
        bne   idle                ; another address: no ACK, ignore the bus
        clr   SDA                 ; ACK the address
        andi  r1, 1
        bne   rd
        ; write: the offset byte, then any further bytes
        wt1   SCL
        wt0   SCL
        set   SDA                 ; release the ACK
        call  rxbyte
        clr   SDA                 ; ACK the offset
        mov   r5, r1              ; address counter = offset
wack:   wt1   SCL
        wt0   SCL
        set   SDA                 ; release the ACK
        call  rxbyte              ; returns only for a further written byte
        clr   SDA                 ; ACK it, discard it
        bra   wack

; ---- read: send bytes from the counter until the host NACKs
rd:     wt1   SCL                 ; ninth clock of the address byte, high
send:   cmpi  r5, 191             ; in a ninth clock's high period: fetch the byte for r5
        beq   ssum
        cmpi  r5, 223
        beq   ssum
        popnb r1
        bcc   stretch             ; inbox empty: stretch the next low period
        call  acc
go:     ldi   r2, 8
        swap  r1
        wt0   SCL
txb:    shl   r1
        wrc   SDA                 ; data bit (1 = released)
        wt1   SCL
        wt0   SCL
        djnz  r2, txb
        set   SDA                 ; release for the host's ACK/NACK
        inc   r5
        andi  r5, 0xFF
        wt1   SCL
        rdc   SDA
        bcc   send                ; ACK: next byte
        bra   idle                ; NACK: wait for STOP and the next START

ssum:   mov   r1, r6              ; CC_BASE at 191, CC_EXT at 223
        andi  r1, 0xFF
        bra   go

stretch:
        wt0   SCL                 ; the host has pulled SCL low
        clr   SCL                 ; hold it low until the byte arrives
        pop   r1
        call  acc
        ldi   r2, 7               ; bits left after this one
        swap  r1
        shl   r1
        wrc   SDA                 ; first data bit
        delay SU_SLOTS            ; tSU;DAT before releasing SCL
        set   SCL
        wt1   SCL
        wt0   SCL
        bra   txb

; ---- acc: add the byte r1 sent at r5 to the check-code sum
acc:    cmpi  r5, 128
        beq   accr
        cmpi  r5, 192
        beq   accr
        add   r6, r1
        ret
accr:   mov   r6, r1
        ret

; ---- rxbyte: receive 8 bits into r1, starting with SCL low. A START seen
; during a bit jumps to start, a STOP to idle; otherwise returns with SCL
; low after the eighth bit.
rxbyte: ldi   r1, 0
        ldi   r2, 8
rxb:    wt1   SCL
        inr   r3, SDA             ; bit sampled at SCL's rise
        bne   h1
h0:     bp0   SCL, rlo
        bp0   SDA, h0
        bra   idle                ; SDA rose while SCL high: STOP
h1:     bp0   SCL, rlo
        bp1   SDA, h1
        bra   start               ; SDA fell while SCL high: repeated START
rlo:    add   r1, r1
        or    r1, r3
        djnz  r2, rxb
        ret
