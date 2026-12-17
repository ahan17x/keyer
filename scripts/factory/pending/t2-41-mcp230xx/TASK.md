# T2-41 `mcp230xx`: Keyer as the I2C controller of MCP23017 I/O expanders

**Role.** Keyer is the I2C controller (master), one thread (T0). The host asks for register
writes and reads; the firmware performs them on the bus and returns what it read. The judge
models the bus: MCP23017 expanders at 0x20 and 0x25, nothing at 0x27. The firmware needs no
register knowledge: it moves bytes.

**Pins.** SCL = uio4 (pin index 4), SDA = uio5 (pin index 5); both have pull-ups. At reset both
are released, so both lines are high; keep them high until your first START. Use open drain
(`OD 4`, `OD 5`): bus outputs are open drain, wired-AND (KT41.17). SDA must be released whenever
an expander drives it (the ACK pulse of every byte you send, the 8 data bits of every byte you
read); the judge fails a run in which SDA reads high while its expander pulls it low. The
expanders never hold SCL low, so SCL may also be push-pull (KT41.17).

**Bus facts.** START: SDA falls while SCL is high; STOP: SDA rises while SCL is high (KT41.1).
SDA changes only while SCL is low (KT41.2). A byte is 8 bits, most significant first, then an
acknowledge pulse: 9 SCL pulses per byte (KT41.3). In the 9th pulse the sender releases SDA;
the receiver pulls it low (ACK) or leaves it high (NACK) (KT41.4). Control byte:
`0 1 0 0 A2 A1 A0 R/W`, R/W = 0 write, 1 read (KT41.6), i.e. ((0x20 | A) << 1) | R/W.

**Host interface (T0 inbox; messages back to back).**
- Write: `A`, `R`, `N`, then N data bytes. Read: `0x80 | A`, `R`, `N`.
- A = 0..7 (A2..A0; bits 6:3 are 0); R = register address 0x00..0x15; N = 1..8, R + N <= 0x16.

**Transfers (KT41.8).**
- Write: S, control (W), R, the N data bytes, P.
- Read: S, control (W), R, repeated START (Sr), control (R), then N bytes from the expander. You
  ACK every byte but the last and NACK the last (KT41.5), then P.
- If the control byte after S gets NACK (SDA high in its 9th pulse), send P at once, push
  `0x01`, and take the rest of that message (a write's data bytes) from the inbox unsent. Every
  other byte is ACKed by the judge's expanders; you may ignore those ACK bits.
- **Outbox (T0)**, per message: `0x00` (control byte ACKed) or `0x01` (NACK); after `0x00` for
  a read, the N bytes read, in order.

**Rate.** I2C Standard-mode, SCL at most 100 kHz (KT41.10). Suggested: SCL low 5 us, high 5 us,
half period = CLK_HZ / 200000 cycles (300 at 60 MHz, 250 at 50 MHz). The expander puts its
data or ACK on SDA up to 3.45 us after an SCL fall (KT41.16); the judge's takes about 3.4 us.

**Timing (checked on the recorded pads, in core cycles, at 60 and 50 MHz).**
1. The recording starts at reset with both lines high (reset is not an edge). Your first edge
   is the first START's SDA fall; tBUF and tSU;STA are not checked before it. Every SCL edge
   lies between a START and its STOP. The run ends with the bus idle (after a STOP).
2. SCL low >= 4.7 us, high >= 4.0 us (KT41.11); SCL rise to next rise >= 10.0 us (KT41.10).
3. START: SDA fall to SCL fall >= 4.0 us (tHD;STA, KT41.12). Sr: SCL rise to SDA fall >= 4.7 us
   (tSU;STA, KT41.13). STOP: SCL rise to SDA rise >= 4.0 us; STOP to next START >= 4.7 us
   (tSU;STO, tBUF, KT41.14).
4. Every SDA change while SCL is low (data, ACK, and the setup of a STOP or Sr) comes at least
   one cycle after the SCL fall and at most 3.45 us after it (tVD;DAT, KT41.15), and at least
   250 ns before the next SCL rise (tSU;DAT, KT41.15). SDA and SCL never change in one cycle.

**Runs.** The judge queues all messages at the start of a run; bytes enter the inbox one per
64 cycles while it has room, so pop each byte when you need it (blocking `POP` is fine). A run
lasts 100 us + for each message (50 us + 12.5 us x 9 x its bytes on the wire), where bytes on
the wire are N + 2 for a write, N + 3 for a read, 1 for a NACKed message. Every transfer, its
STOP and its outbox bytes must be done by then. At 10 us per SCL pulse that leaves 25 % plus
50 us per message for START, Sr, STOP and your own overhead.

**What the judge does.** Runs `mcp230xx.s` on the golden model at 60 and 50 MHz with 10
messages (fixed seed): random register writes and reads of 1 to 8 bytes to 0x20 and 0x25, one
write and one read to 0x27 (NACK). It decodes SCL and SDA with sigrok's `i2c` (scl, sda) and
`mcp230xx` with `type=MCP23017`: the decoder's "Write <REG>: hh" / "Read <REG>: hh" for every
data byte must equal the bytes asked for and the bytes the expanders sent, with no warning or
error annotation from either layer. The decoder shows a read only in the form above (register
write, Sr, read). It also checks the outbox, the expander model's log of every byte and of your
ACK/NACK bits, the timing rules above, and that an edited recording (one SDA bit inverted)
does not decode the same. The RTL run writes IODIRA/IODIRB of 0x20 and reads GPIOA/GPIOB.

**Rules.** File `mcp230xx.s`, with `.equ CLK_HZ, 60000000`; derive every delay from `CLK_HZ`.
It must assemble with `keyerasm -D CLK_HZ=60000000` and `-D CLK_HZ=50000000`, and
`--check-timing` must report 0 faults at both clocks and with no `-D`. Its output may contain
no LATE, UNBOUNDED or LIMIT line, even a waived one (the repository's CI refuses them); waived
WAITS lines are allowed. At most 256 words. Thread 0 only.

**Facts** (ids above, sources in the judge's facts file): KT41.1-6 and 10-17 from NXP UM10204
Rev. 7.0 (I2C) and the Microchip MCP23017 data sheet DS20001952C (KT41.6, 8, 11-14, 16).
