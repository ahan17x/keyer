; A third core on a shared I2C bus that breaks the next transfer on purpose
; (Keyer-N, SEMANTICS 16.3; DECISIONS D-071 stage 2 (d)), one thread.
; Open-drain on the same pins as fw/i2c_master.s and fw/i2c_slave.s, with
; the pins shared (wired-AND) between the tiles, so it can only pull a line
; low, as a faulty device on a real bus would.
;
; Host protocol (inbox): MODE, N, then the thread waits for a START (SDA
; falling while SCL is high) and:
;   MODE 1, NACK: holds SDA low through the first address bit. The master
;          sends that bit as 1 (every 7-bit address from 0x40 up), the
;          target reads 0, takes the address for another device's and does
;          not acknowledge: the master sees a NACK. N is ignored.
;   MODE 2, stretch: lets N falling SCL edges pass after the START's own
;          (9: the address byte and its ACK bit), then holds SCL low for
;          STRETCH cycles: the master has to wait.
; Then it waits for the next pair. The tile's capture engine records the
; bus (configured by the host; this firmware uses words 0 to 31).

.equ SCL, uio2
.equ SDA, uio3
.equ STRETCH, 600               ; cycles SCL is held low in mode 2

init:
        od    SCL               ; open-drain, released
        od    SDA
        ldw   r1, STRETCH
cmd:
        pop   r0                ; mode
        pop   r2                ; falling SCL edges to let pass (mode 2)
start:
        wtf   SDA
        bp0   SCL, start        ; SDA fell with SCL low: data, not a START
        wtf   SCL               ; the START is over: the first bit's low phase
        cmpi  r0, 1
        bne   stretch
        clr   SDA               ; SDA is low already (START): keep it low
        wtf   SCL               ; the first address bit's clock pulse is over
        set   SDA
        bra   cmd
stretch:
        wtf   SCL
        djnz  r2, stretch
        clr   SCL               ; the master holds SCL low too, until it lets go
        sett  r1
        waitd 1
        set   SCL
        bra   cmd
