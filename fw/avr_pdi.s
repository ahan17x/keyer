; avr_pdi.s: AVR XMEGA PDI programmer (TASK.md task 32), thread 0 only.
;
; What it does: plays the programmer side of PDI. After start-up it clocks
; PDI_CLK continuously (IDLE bits, DATA high, between packets) and, per host
; packet, sends NTX bytes as PDI frames (start 0, 8 data bits LSB first, even
; parity, two stop bits 1), then, if NRX > 0, keeps clocking with DATA
; released, finds each of the NRX answer frames' start bits and pushes each
; received data byte to the outbox. After the last answer frame it clocks the
; target's two stop bits and at least two IDLE bits (K32.12 needs one; the
; packet fetch adds one) before its next start bit.
;
; Pins: PDI_CLK = uo5 (pin 21), push-pull output, 0 from reset.
;       PDI_DATA = uio4 (pin 4), open drain (pulled up on the bench): a 0 bit
;       drives it low; a 1 bit (stop bits, IDLE) or receiving releases it.
;       Open drain means DATA is never driven high, so there is no
;       turnaround to manage and no DATA edge before the first start bit.
; Bit cell: the falling PDI_CLK edge starts it on a timer tick; DATA is written
;       in the next slot (2 cycles after the fall, K32.8); the rising edge comes
;       one half period later on the next tick and DATA is sampled in the slot
;       after it. Timer period = CLK_HZ / (2 * PDI_HZ) cycles (one half bit).
; Start-up: DATA untouched; first PDI_CLK edge is a rise about 5 us after
;       cycle 0 (K32.4, K32.5), then at least 19 IDLE bits (20 rising edges
;       with DATA high) before the first start bit.
;
; Host interface (thread 0 inbox): per packet NTX (1..255), NRX (0..255), then
;       the NTX bytes. Bytes not yet in the inbox are waited for while clocking
;       IDLE bits. Received data bytes go to the outbox in order (parity of
;       received frames is not checked). PUSH blocks only if the outbox is full
;       (the clock then holds high until the host reads).
;
; Limits: PDI_HZ up to CLK_HZ / 48 (half period >= 12 slots, see .assert);
;       half period at most 50 us. If no answer start bit is found within
;       HUNT_BITS bit times the rest of that packet's answer is abandoned.
;       Instructions are not decoded (K32.10).
;
; TASK.md facts used: K32.1, K32.2, K32.3 (frame), K32.4, K32.5 (enable
;       sequence), K32.6 (phase limits), K32.7 (never 11 low bits: a frame has
;       at most 10), K32.8 (edges), K32.10, K32.11 (guard time: hunt for the
;       start bit), K32.12 (IDLE bit before turning back).

        .equ  CLK_HZ, 60000000
        .equ  PDI_HZ, 1000000

        .equ  CLK,  uo5
        .equ  DATA, uio4

        .equ  HALF, CLK_HZ / (2 * PDI_HZ)      ; timer period: half a bit, cycles
        .equ  STARTP, CLK_HZ / 200000          ; 5 us: first rising edge
        .equ  IDLE0, 18                        ; IDLE bits before the first frame
        .equ  HUNT_BITS, 1000                  ; give up waiting for an answer frame

        .assert HALF >= 24, "PDI_HZ too fast for CLK_HZ: a half bit needs 12 slots"
        .assert HALF <= CLK_HZ / 20000, "half period over 50 us"

start:
        od    DATA                  ; open drain, released: DATA stays high
        ldw   r0, STARTP
        sett  r0
        waitd 1
        set   CLK                   ; first PDI_CLK edge: a rise at about 5 us
        ldw   r0, HALF
        sett  r0
        ldi   r4, IDLE0
init:
        setc
        call  bit
        djnz  r4, init

; ---- next packet: NTX, NRX, then NTX bytes -------------------------------
main:
        popnb r4                    ; NTX
        bcs   getnrx
        setc
        call  bit                   ; IDLE bit while the inbox is empty
        bra   main
getnrx:
        setc
        call  bit                   ; one IDLE bit
nrx:
        popnb r5                    ; NRX
        bcs   txnext
        setc
        call  bit
        bra   nrx

; ---- send one frame per byte ---------------------------------------------
txnext:
        popnb r1                    ; next data byte
        bcs   txframe
        setc
        call  bit                   ; IDLE bit while the byte is not there yet
        bra   txnext
txframe:
        clc
        call  bit                   ; start bit 0
        ldi   r2, 0                 ; parity accumulator (bit 0)
        ldi   r3, 8
txbit:
        xor   r2, r1                ; r2[0] ^= data bit
        shr   r1                    ; C = data bit, LSB first
        call  bit
        djnz  r3, txbit
        shr   r2                    ; C = XOR of the data bits: even parity
        call  bit
        setc
        call  bit                   ; stop bit 1
        dec   r4
        bne   txmore
        cmpi  r5, 0                 ; last frame: Z = no answer to read
        setc
        call  bit                   ; stop bit 2 (bit keeps Z)
        beq   main
        bra   rxframe
txmore:
        setc
        call  bit                   ; stop bit 2
        bra   txnext

; ---- read NRX frames ------------------------------------------------------
; DATA is already released (the stop bits were releases). The target waits
; its guard time in IDLE bits, then sends; IDLE bits may separate its frames.
rxframe:
        ldw   r3, HUNT_BITS
hunt:
        setc
        call  bit                   ; C = DATA at the rising edge
        bcc   rxstart
        djnz  r3, hunt
        bra   main                  ; no answer: give up the rest of it
rxstart:
        ldi   r1, 0
        ldi   r3, 8
rxbit:
        setc
        call  bit
        rcr   r1                    ; data bit into r1[15], LSB first
        djnz  r3, rxbit
        swap  r1                    ; byte into r1[7:0]
        setc
        call  bit                   ; parity bit (not checked)
        push  r1
        dec   r5
        bne   rxframe
        setc
        call  bit                   ; target's stop bit 1
        setc
        call  bit                   ; target's stop bit 2
        setc
        call  bit                   ; our IDLE bit (K32.12)
        bra   main

; ---- one bit cell ---------------------------------------------------------
; In: C = value for DATA (1 releases). Out: C = DATA sampled at the rise.
bit:
        waitd 1                     ; timing: the push before this waits only while the host has not read the outbox
        clr   CLK                   ; falling edge: the cell starts
        wrc   DATA                  ; DATA changes 2 cycles after the fall
        waitd 1
        set   CLK                   ; rising edge: the target samples
        rdc   DATA                  ; we sample (level at the rise)
        ret
