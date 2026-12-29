# Task R2-29: `at21cs`, an AT21CS01 single-wire serial EEPROM

Write `at21cs.s`: Keyer is the **device** (slave), an Atmel AT21CS01 on its one-wire bus SI/O. The judge is the bus
master, and at times also a second slave on the same wire. Facts carry their ids (KR29.n); the times are the datasheet's.

**Pin:** SI/O is `uio4` (pin 4), open drain (KR29.1): pull it low or let it go, never drive it high. The judge's wire has
a pull-up with no rise time. In hardware the pull-up (1.7 to 3.6 V) is outside the chip. Use no other pin.

## The wire

The line rests high. The master starts **every** bit frame, in both directions, by pulling the line low (KR29.1). All
times below count from that falling edge. Bytes go most significant bit first (KR29.2); a ninth frame goes the other way:
0 is ACK, 1 is NACK (KR29.3). HS is High Speed Mode, SS Standard Speed Mode. In us:

| | HS | SS | |
|---|---|---|---|
| tLOW1, bit 1 to the device: low for | 1 to 2 | 4 to 8 | KR29.17 |
| tLOW0, bit 0 to the device: low for | 6 to 16 | 24 to 64 | KR29.16 |
| tRD, bit from the device: the master pulls low for | 1 to 2 | 4 to 8 | KR29.18 |
| **tHLD0, a 0 from the device: line low until** | **2 to 6** | **8 to 24** | KR29.20 |
| tBIT, falling edge to falling edge | 8 to 25 | 40 to 100 | KR29.15 |
| tRCV, high before the next falling edge, at least | 2 | 8 | KR29.21 |
| tHTSS, high for a Start or a Stop, at least | 150 | 600 | KR29.14 |
| tRESET, low for a reset, at least | 48 | 480 | KR29.10 |

- Bit to the device: sample after the longest tLOW1 and before the shortest tLOW0 (KR29.4).
- Bit from the device: for a 0 (data or ACK) pull low while the master still does, so begin **within 1 us (HS) or 4 us
  (SS)** of the falling edge, and let go inside tHLD0. For a 1 (data or NACK) do not drive (KR29.5, KR29.6).
- Start and Stop are the same thing: the line high for tHTSS, no edge (KR29.7). A high longer than any bit frame allows
  and shorter than tHTSS never occurs, nor does a low between tLOW0's and tRESET's limits.
- Reset (KR29.8, KR29.11 to 13): the master holds the line low for tRESET of the present speed, lets go, waits 8 us or
  more, then pulls low for 1 to 2 us. The device answers this one pulse, the discovery request: it begins to pull within
  1 us and lets go **8 to 24 us** after the falling edge. After a reset the device is always in HS. A Start (150 us) follows.
- Noise (KR29.22): in SS the device ignores pulses of up to 0.5 us in input bit frames. The judge puts them there in one
  test: at most one a frame, to high inside a tLOW0 or to low in the high part of any frame the master sends (its ACK and
  NACK too), 0.1 to 0.5 us long, at least 2 us away from the frame's own edges. The datasheet does not say what the
  noise looks like; this is the judge's reading. There is none in HS, in resets, in starts and stops, or in output frames.

## Transactions

After a Start comes the **device address byte** (KR29.25): opcode in bits 7:4, slave address in 3:1, R/W in 0 (1 = read).

- Another slave address, or opcode 0, 3, 4, 5, 6, 8, 9 or Fh: no response (which the master reads as NACK), and ignore
  the wire until the next Start (KR29.26) or reset. If the second slave is addressed, its bits and ACKs follow on the wire,
  its data may look like your address byte, and you stay silent.
- **Ah, R/W 0**: ACK; the memory address byte (bit 7 is a don't care, KR29.27): ACK; then 1 to 8 data bytes, an ACK for
  each (KR29.30). A Stop after the ACK of a data byte commits the write. A Stop anywhere else (inside any byte), or a
  reset, aborts it. With no data byte this is the first half of a random read: a repeated Start follows.
- **Ah, R/W 1**: ACK, then the device sends data bytes. After each the master sends ACK (send the next one) or NACK (the
  read is over) (KR29.31).
- **Bh**, the Security Register: exactly as Ah, both ways (KR29.28, KR29.35).
- **Read-only memory** (KR29.33, KR29.34): for Ah the ROM zone is bits 6:5 of the memory address; for Bh there is one lock
  bit. Writing there: ACK the device address and the memory address, but **NACK the first data byte**, drop the write and
  be ready for the next Start. Reading there is normal.
- **Ch, R/W 1**: ACK, then the Manufacturer ID 00h D2h 00h; if the master ACKs the third byte it starts again at the
  first. **Ch, R/W 0**: NACK (KR29.32).
- **Dh (SS), Eh (HS)** (KR29.29): one byte. R/W 0: ACK (in the old speed), then the new speed holds from the end of that
  frame, also if it was that speed already. R/W 1: ACK if the device is in that speed, else NACK.

After a NACK in either direction the device ignores the wire until the next Start or reset. Opcodes 1, 2 and 7h (permanent
locks) are never sent to your address, nor writes to Security Register 00h to 0Fh, nor more than 8 data bytes in a write.

Examples for slave address 0, `+` ACK, `-` NACK: ID read `C1+ 00+ D2+ 00-`; byte write `A0+ 2C+ 96+` Stop; random read
`A0+ 2C+` Start `A1+ 5A-`. E1h in HS is lows of 1-2, 1-2, 1-2, 6-16, 6-16, 6-16, 6-16, 1-2 us; in the ninth frame the
master pulls for 1-2 us and your ACK keeps the line low until 2-6 us.

## Host interface

The chip has no data memory for 128 bytes, so the host keeps the memory and the address pointer.

Thread 0's inbox, first byte, before the first edge: bits 2:0 your slave address; bit 3 = 1: Security Register locked;
bit 4+z = 1: ROM zone z (0 to 3) is read-only. Every later byte is read data: the bytes your device sends in Ah and Bh
reads, in order, one inbox byte each, across all reads of the run. The judge queues exactly as many as will be read, and
they are always there in time. Your firmware may take bytes ahead of time, but must lose none and send each once.

Thread 0's outbox gets records of two bytes, and nothing else goes to either outbox:

| record | when |
|---|---|
| 5Ah, 00h | a reset with its discovery response |
| 44h, v | the device address byte v was ACKed (all opcodes, R/W 0 and 1) |
| 41h, v | the memory address byte v was ACKed (v as received, with bit 7) |
| 57h, v | the data byte v was ACKed |
| 53h, n | the write was committed by a Stop after n data bytes, n = 1 to 8 |

An aborted write has its 41h and 57h records but no 53h. Push records in the order of events, as they happen: the judge
compares the whole outbox at the end of the run, which comes at least 200 us after the last tHTSS.

## What the judge does

- It runs at 60 and 50 MHz. The line is high from cycle 0; the first edge, the start of a reset, comes 200 us after it.
  Before it do not touch the line. Each run is one reset, then 4 to 45 transactions, some with more resets (also in SS,
  and in the middle of a write, at a bit boundary; never while your device sends).
- Every time of the master is inside the table, at its ends in some runs and random in others; it lets go of tRD after
  1.0 to 1.8 us (HS) or 4.0 to 7.2 us (SS) and samples up to 1.95 or 7.8 us. A repeated Start is one tHTSS of high; between
  transactions there are at least two (Stop and Start), after a committed write also tWR, 5 ms (KR29.23, KR29.36). Around
  a Dh or Eh with R/W 0 the 600 us apply.
- Its decoder reads the recorded edges alone: every frame inside the table, bytes, ACKs and NACKs as above. The outbox
  must match. In the timing test your pull must also start and end as in the table and never fall outside your own 0 bits.
- Runs last up to 80 ms and go on for 300 us after the last tHTSS. The RTL run is 2.9 ms at 60 MHz, HS only: ID read, a
  random read of 2 bytes, a write of 2. There the host takes outbox bytes over SPI, up to 2000 cycles each.

## Rules

- The file is `at21cs.s`, with `.equ CLK_HZ, 60000000`; derive all timing from `CLK_HZ`. It must assemble with
  `keyerasm -D CLK_HZ=60000000` and `-D CLK_HZ=50000000`.
- `--check-timing` (with no -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, even a waived one;
  waived WAITS lines are allowed.
- One tile, both threads allowed, thread 0 started by the host. At most 256 words if it fits (then it runs on any tile);
  up to 512 are allowed (tile 0 only).
