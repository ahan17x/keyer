# Task R2-38 `sdi12`: an SDI-12 sensor (Version 1.4)

Write `sdi12.s`: Keyer is the bus side of an SDI-12 sensor. A data recorder wakes it with a break and sends commands; it
answers. The host is the sensor's application: it supplies the measured text; everything on the wire (break, address,
parity, timing, line direction, CRC, abort, service request) is yours. Ids `KR38.n` name the source of each fact.

## 1. The file
- `.equ CLK_HZ, 60000000`; all timing derived from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000`,
  `=50000000` and `=960000`. The long runs and the RTL run use **960 kHz** (800 cycles a bit) with the same real times.
- `keyerasm --check-timing` (no -D, and at 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, not even a waived one.
  Waived WAITS lines are allowed.
- One tile; the host starts thread 0; thread 1 is yours to start. At most 256 words if it fits, up to 512 allowed.

## 2. Pins and characters
| pin | name | meaning |
|---|---|---|
| ui3 (11) | RXD | the level of the bus, always, **your own characters included** |
| uo5 (21) | TXD | the level you put on the bus while DE is 1; free while DE is 0 |
| uo6 (22) | DE | 1 = your transmitter is on, 0 = line released |

On all three pads **1 is marking (binary 1, also the idle line), 0 is spacing (binary 0)**. The real line is one three-state
wire with negative logic, marking the low voltage and spacing 3.5 to 5.5 V (KR38.3, .32); a transceiver outside the chip
inverts and makes the levels. After reset both outputs are 0, so the line is released; RXD is 1 (it may read 0 in the first
two cycles).
- 1200 baud (KR38.1): a bit is 1/1200 s. A character is a start bit (0), 7 data bits least significant first, an **even**
  parity bit, a stop bit (1) (KR38.2). "End of a character" below is 10/1200 s after the falling edge of its start bit.
- CRC (KR38.20, .21): crc = 0; for each character from the address up to, not including, CR, as 7 bits without parity:
  crc ^= character, then 8 times: if bit 0 is 1, crc = (crc >> 1) ^ 0xA001, else crc >> 1. It is sent as three characters
  before CR LF, each with parity as usual: 0x40 | crc >> 12, 0x40 | (crc >> 6 & 0x3F), 0x40 | (crc & 0x3F).
- An address is one character: 0-9, A-Z or a-z (KR38.15).

## 3. Listening
- **Standby** is the state after start. Only a break leaves it (KR38.11). RXD at 0 for 12.0 ms or more is a break, in
  every state in which you listen; less than 6.1 ms never is; between them either is right (KR38.4, .5).
- After a break, wait for marking without a gap: 8.33 ms or more must be enough, less than 7.9 ms must not (KR38.6).
  What comes too early is not looked at: neither answered nor reported, and you go on waiting for the marking.
- Then look for an address. No start bit for a time between 87 ms and 100.4 ms of marking: standby (KR38.11, .12). The
  marking counts from the end of the break or of the last character on the line, your own included.
- The first character must be your address, or `?`. Anything else: standby, report nothing. A wrong parity or stop bit in
  it: no answer, report nothing (standby or not is your choice, the judge sends a break next). Other sensors' commands and answers may follow on the line; they are not for you, whatever they contain.
- A command is address ... `!`, printable characters, at most 1.66 ms apart (KR38.10, .16). It is **broken off** by a
  wrong parity bit, a stop bit that is 0, a pause (8.33 ms of marking or more; the judge pauses at least 17 ms) or a break
  before it is complete. Then there is no answer (KR38.28). After a pause look for an address again; after a wrong
  character wait for 8.33 ms of marking, then look for an address, in both cases without a new break; the recorder tries
  again 17 ms or more after its last character (KR38.27). After a break do what a break asks.
- You must be ready for the first command after the first break (the source would allow 100 ms to wake up).
- The recorder's bits are within 1% of 1/1200 s (the source gives no figure, KR38.33 is unverified).

## 4. The host's side: thread 0's inbox and outbox
**Outbox:** each good character of a command to you (address or `?` first, 7 bits, parity removed), in order, `!` last, as
soon as it has been checked, stop bit included. If the command is broken off after its first character: one 0x15, once,
in place of the rest. If a measurement is aborted: one 0x18. Nothing else, ever.

**Inbox:** first your address, one byte, there before the run. Then one record for each complete command except the three you
answer alone: the body of the answer (0 to 75 printable characters, without your address), then one byte:

| last byte | you send |
|---|---|
| 0x0D | address, body, CR, LF |
| 0x03 | address, body, 3 CRC characters, CR, LF |
| 0x05 | address, body, CR, LF; then a measurement is running (below) |
| 0x15 (alone) | nothing: DE stays 0; go on as after a wrong character |

- The record's first byte is there before the run (short runs) or at most 3 ms after you put `!` into the outbox; the rest
  follows faster than you can send it. So take nothing from the inbox except: the address at the start, a record after a
  command that needs one, and the ready byte while a measurement runs.
- **You answer alone, with no record:** `a!` and `?!` with `a` CR LF (KR38.18), and `aAb!` (change address) with `b` CR LF;
  from then on `b` is your address, at once (KR38.19). A command whose second character is `A` is always `aAb!` with a valid
  b, and `?` is never sent with anything but `!`. Every other command gets a record, whatever it says.
- **While a measurement runs** (KR38.24, .25) there is no 100 ms timeout. Either the inbox gives 0x06, 20 ms or more after
  your answer: send the service request, address CR LF. Or a break comes: the measurement is aborted, put 0x18 into the
  outbox, go on as after any break. No 0x06 comes then, and none comes within 10 ms of other traffic.
- After an answer or a service request look for an address, no break needed. The next command starts 8.4 ms or more after
  the end of your last character.

## 5. Your answers: limits, all measured on the edges
| what | limit | source |
|---|---|---|
| end of `!` to your first start bit | 7.93 to 15.40 ms | KR38.8 |
| DE = 1 with TXD = 1 (marking) before the first start bit | at least 7.93 ms | KR38.8 |
| DE rises | not before 9.25/1200 s after the start edge of `!` | this sheet's: the recorder still sends |
| service request: 0x06 into the inbox to the start bit | at most 20 ms, same marking before it | this sheet's |
| marking between your characters | 0 to 1.66 ms, no tolerance | KR38.10 |
| each edge in a character, from its own start edge | k/1200 s to 0.04 ms | this sheet's; the source has 0.40 ms (KR38.13) |
| whole answer, first start bit to end of LF | 380.4 ms with a body up to 35 characters; longer: 780.4, with CRC 810.4 | KR38.14 |
| DE falls after the end of LF | 0 to 7.90 ms (0.04 ms early is allowed) | KR38.9 |

The line is marking for as long as DE is 1 and no character is being sent. DE is 1 for answers and service requests only.

## 6. Examples from the source (KR38.22, .23, .26)
`0M!` record `0053` 05 -> `00053`; 06 -> `0`; `0D0!` record `+3.14+2.718+1.414` 0D -> `0+3.14+2.718+1.414` (CR LF after each).
With CRC (03): `0+3.14` OqZ; `0+3.14+2.718+1.414` Ipz; `0+1.11+2.22+3.33+4.44+5.55+6.66` I]q; empty body, `0`: AP@.
`0` (0x30) on the wire: 0 0000110 0 1. `M` (0x4D): 0 1011001 0 1. `!` (0x21): 0 1000010 0 1.

## 7. What the judge does
It plays the recorder and the host, records RXD, TXD and DE, reads the conversation back from the edges with its own decoder
(sigrok's uart decoder, 7E1, must read the same characters), and compares it, the outbox and section 5 with what was meant.
- 60 and 50 MHz: one break, one 4-character command, an answer with a CRC, the record in the inbox before the run; about
  0.15 s. 960 kHz: eight conversations of 1 to 2 s, with random addresses, commands and bodies up to 75 characters, examples,
  address change, service requests with and without a break after them; wrong parity and stop bits, commands cut short, other
  addresses, the timeouts of section 3 from both sides, low pulses up to 6.0 ms, short marking, an aborted measurement.
- The first edge comes 2 ms or more after the start. The host empties the outbox all the time. The RTL run is one short
  exchange at 960 kHz, records in the inbox before the run.
