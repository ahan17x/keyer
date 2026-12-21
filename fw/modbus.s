; modbus.s: Keyer as a Modbus RTU server (slave device), thread 0.
;
; What it does. Receives Modbus RTU requests (19200 bit/s, 8 data bits
; LSB first, even parity, 1 stop bit) on RX, checks the CRC-16 over the
; whole frame (it ends at 0, KT25.9/10/18) and the server address, and
; answers on TX:
;   function 3 (Read Holding Registers, KT25.11): addr 03 2Q, then 2Q bytes
;     popped from the inbox in order, CRC (Q is the request's QL byte);
;   function 6 (Write Single Register, KT25.12): echo of the request (addr
;     06 AH AL VH VL CRC), then the 4 data bytes AH AL VH VL are pushed to
;     the outbox;
;   any other function: exception addr (f + 0x80) 01 CRC (KT25.13/14).
; A frame for another address or with a wrong CRC gets no response, takes
; no inbox byte and pushes no outbox byte (KT25.15, KT25.16, KT25.19).
; The end of a request is found by silence (KT25.4), not by its function:
; no start bit within 28 T of a stop bit's end ends the frame. The
; response's first start edge comes 45 T after the end of the request's
; last stop bit (window 38.5 T to 80 T); its characters go back to back.
; The CRC is computed bit by bit in firmware, inside the receive and
; transmit bit loops (preset 0xFFFF, reflected polynomial 0xA001); it is
; sent low byte first (KT25.17).
;
; Pins: uo5 (pin 21) TX, server to client, set high (idle) at once after
; reset; ui3 (pin 11) RX, from the client.
;
; Host interface (thread 0). Inbox: first the server address (1 to 247,
; KT25.2), then the stream of register data bytes that function 3 answers
; send (high byte, low byte, ...). Outbox: the 4 data bytes of each
; accepted function 6 request (address high, low, value high, low).
;
; Limits. Only the first 6 bytes of a request are kept (address, function,
; 4 data bytes); longer requests (function 16) are checked by CRC only.
; Function 3 takes Q from the low quantity byte and assumes Q = 1..8 (no
; exception 03 for a bad quantity); a request shorter than 6 bytes is not
; checked for length. Received parity and stop bits are not checked. The
; inbox must hold the register bytes when a read is answered (a POP that
; blocks stretches the response). Bit times are half-bit timer ticks,
; HALF = CLK_HZ / 38400 rounded (60 MHz: 1563, 50 MHz: 1302, 4.8 MHz: 125).
;
; Facts relied on (TASK.md): KT25.1, KT25.2, KT25.3, KT25.4, KT25.5,
; KT25.6, KT25.7, KT25.8, KT25.9, KT25.10, KT25.11, KT25.12, KT25.13,
; KT25.14, KT25.15, KT25.16, KT25.17, KT25.18, KT25.19.
;
; Registers: r0 bit count (receive) / byte to send, r1 CRC, r2 half-bit
; period (receive) / parity (transmit), r3 byte count / scratch, r4 own
; address, r5 r6 r7 the first 6 request bytes (r5 = function:address,
; r6 = AL:AH, r7 = QL:QH or VL:VH).

        .equ CLK_HZ, 60000000
        .equ HALF, (CLK_HZ + 19200) / 38400   ; half a bit time, cycles
        .equ TX, uo5
        .equ RX, ui3
        .equ TMO, 57        ; half bits from the stop-bit middle to the end-of-frame decision (28 T of silence)
        .equ RSP, 32        ; half bits from that decision to the first start bit, less 2 (response at 45 T)
        .assert HALF >= 40, "CLK_HZ too low: the bit loops need HALF >= 40 slots"
        .assert HALF <= 65535, "CLK_HZ too high for a 16-bit timer period"

start:
        set   TX                ; idle high
        wt1   RX                ; let the synchroniser settle
        pop   r4                ; own server address

frame:
        ldw   r1, 0xFFFF        ; CRC preset
        ldi   r3, 0             ; bytes received
        ldw   r2, HALF
        wt0   RX                ; start bit of the first character

rxbyte:
        sett  r2                ; tick every half bit from the start edge
        ldi   r0, 8
        waitd 1                 ; middle of the start bit
rxbit:
        waitd 2                 ; middle of a data bit
        rdc   RX
        bcc   rx1
        xori  r1, 1             ; CRC: bit into the low bit
rx1:    shr   r1
        bcc   rx2
        xori  r1, 0x01          ; CRC ^= 0xA001
        swap  r1
        xori  r1, 0xA0
        swap  r1
rx2:    cmpi  r3, 6             ; keep the first 6 bytes
        bcc   rx3
        rdc   RX
        rcr   r7                ; 48-bit shift register r7:r6:r5
        rcr   r6
        rcr   r5
rx3:    dec   r0
        bne   rxbit
        waitd 4                 ; parity bit, then the middle of the stop bit
        inc   r3
        ldw   r2, HALF
        setd  TMO
        wt0t  RX                ; next start bit, or silence
        bcc   rxbyte

        ; end of frame: CRC residue 0 and our address, else no response
        mov   r1, r1
        bne   frame
        mov   r0, r5
        andi  r0, 0xFF
        cmp   r0, r4
        bne   frame
        waitd RSP               ; timing: waits for the request to end (silence after its last stop bit)
        ldw   r1, 0xFFFF
        ldi   r2, 0
        mov   r0, r5
        call  txbyte            ; address
        mov   r3, r5
        swap  r3
        andi  r3, 0xFF          ; function
        cmpi  r3, 3
        beq   f3
        cmpi  r3, 6
        beq   f6
        mov   r0, r3            ; exception: function + 0x80, 01 Illegal Function
        ori   r0, 0x80
        call  txbyte
        ldi   r0, 1
        call  txbyte
        bra   sendcrc

f3:     mov   r0, r3
        call  txbyte            ; 03
        mov   r3, r7
        swap  r3
        andi  r3, 0xFF          ; Q
        add   r3, r3            ; byte count 2Q
        mov   r0, r3
        call  txbyte
f3l:    pop   r0                ; register bytes from the inbox
        call  txbyte
        dec   r3
        bne   f3l               ; bound 16
        bra   sendcrc

f6:     mov   r0, r3
        call  txbyte            ; 06
        mov   r0, r6
        call  txbyte            ; AH
        mov   r0, r6
        swap  r0
        call  txbyte            ; AL
        mov   r0, r7
        call  txbyte            ; VH
        mov   r0, r7
        swap  r0
        call  txbyte            ; VL

sendcrc:
        mov   r3, r1
        mov   r0, r3
        call  txbyte            ; CRC low
        mov   r0, r3
        swap  r0
        call  txbyte            ; CRC high
        mov   r0, r5
        swap  r0
        andi  r0, 0xFF
        cmpi  r0, 6
        bne   frame
        push  r6                ; AH
        swap  r6
        push  r6                ; AL
        push  r7                ; VH
        swap  r7
        push  r7                ; VL
        jmp   frame

; Send r0[7:0] as one character (start, 8 data LSB first, even parity,
; stop) on the half-bit timer grid, adding the data bits to the CRC in r1.
; r2 (parity) is 0 on entry and on return. Returns right after the stop
; bit's edge; the next call's first WAITD ends the stop bit.
txbyte:
        ldih  r0, 1             ; end marker above the 8 data bits
        waitd 2                 ; timing: the stop bit's end; a POP before the call may wait for the host
        clr   TX                ; start bit
        shr   r0
txb:    waitd 2
        wrc   TX                ; data bit
        bcc   tx1
        xori  r1, 1
        xori  r2, 1             ; parity
tx1:    shr   r1
        bcc   tx2
        xori  r1, 0x01          ; CRC ^= 0xA001
        swap  r1
        xori  r1, 0xA0
        swap  r1
tx2:    cmpi  r0, 1
        beq   tx3
        shr   r0
        bra   txb
tx3:    shr   r2                ; C = parity, r2 = 0
        waitd 2
        wrc   TX                ; parity bit
        waitd 2
        set   TX                ; stop bit
        ret
