# R2-33 `directnet`: Keyer as a Koyo DirectNET slave station

Write `directnet.s`. Keyer is a slave (a PLC's port) in HEX mode; the judge's Python model is
the master, which enquires, sends a header and writes or reads blocks. Keyer checks what
it receives, answers ACK or NAK, and sends the blocks of a read. Numbers in frames are
hexadecimal. KR33.n are the judge's fact ids; "this sheet's" marks what no source gives.

## Pins and characters
- `ui3` (pin 11): the master's line, in. `uo5` (pin 21): Keyer's line, out. Logic levels: a 1,
  and an idle line, is high; a transceiver outside makes the RS232 or RS422 voltages (KR33.31).
- 19200 bit/s (KR33.1). A character is 11 bits: start 0, 8 data bits least significant first,
  odd parity (data and parity hold an odd number of ones), stop 1 (KR33.2 to KR33.4).
- A character with wrong parity or a stop bit of 0 is a **bad character**.

## Host interface
Inbox of thread 0: first one byte, the station address (01 to 5A), there from the first
cycles. After that only the data bytes of blocks Keyer sends. Outbox of thread 0, in the
order things happen (thread 1's outbox stays empty):

| When | Bytes |
|---|---|
| a header arrives | `01` at its SOH, then its bytes 2 to 15 as they arrive (14 bytes), then the answer: `06` or `15` |
| a data block arrives (write) | `02` at its STX, then its data bytes as they arrive, then the answer: `06` or `15` |
| Keyer needs the data of a block (read) | `11` for the next block, `12` for the same block again after a NAK |
| the master's EOT arrives where this sheet lets it come | `04` |
| Keyer gives up (time-out) | `18`, after the `01` and the bytes 2 to 15 that did arrive, if any did |

A bad character is pushed too, with any value. After `11` or `12` the host puts exactly that
block's data bytes into the inbox, one every 64 cycles while there is room. In the RTL run
they are there from the start, behind the address: never empty the inbox. The host takes a
byte from the outbox at least every 2000 cycles.

## Enquiry (KR33.7 to KR33.10)
`4E`, station address + 20, `05`. Keyer answers `4E`, address + 20, `06`.
- Outside a request, the last three characters received count: `4E 4E 22 05` holds an
  enquiry of station 02, and for station 2E the enquiry is `4E 4E 05`.
- The answer waits for a silence of two character times: it starts no sooner than 32
  bit times after the start edge of the `05` character (22 bit times after the middle
  of its stop bit). Another character that starts within 20 bit times of that edge
  cancels the enquiry; that character may be the `4E` of a new one. The judge starts
  none between 20 bit times and the end of Keyer's answer.
- No answer at all to another station's address, any other traffic, or an enquiry with a bad
  character in it (this sheet's). Requests to other stations pass on `ui3` and can hold
  Keyer's enquiry inside their data, followed at once by more characters.

## Header, 17 characters (KR33.11 to KR33.15)
`01`, target address (2), function (1), data type (1), reference address (4), complete blocks
(2), bytes in the last block (2), master (2), `17`, LRC. Fields of two and four characters are
digits `30`-`39`, `41`-`46`, most significant first. The target is the plain station address,
without the 20. Function `30` is read, `38` write. LRC: exclusive OR of bytes 2 to 15.
- Keyer answers one character: `06` if all is right, else `15` (NAK) (KR33.22 to
  KR33.24). NAK, after the 17th character, for: a bad character, a wrong LRC, a target
  that is not Keyer, a function other than `30`/`38`, byte 16 not `17`. Data type,
  reference address and master are only reported. `01` itself is always right.
- After a NAK the master sends the header again, or `04`: the request is over.
- The manual's example: `01 30 34 30 31 34 31 30 31 30 31 39 30 30 31 17 08`: station 04, read,
  type 31, address 4101, 1 complete block and 90 (144) bytes more (KR33.16).

## Data blocks (KR33.17, KR33.18)
`02`, the data, `17` or `03`, LRC. Complete blocks have 256 data bytes; then comes one of
the header's "bytes in the last block", if that is not 0. The last block ends with `03`,
every one before it with `17`; so with 02 complete blocks and 00 bytes the second block
ends with `03`. LRC: exclusive OR of the data bytes only. Data can have any value, control
codes too: count, do not search. `02 21 32 03 51 03 41` is a last block of four bytes (KR33.19).
A request can ask for 1 to 65,791 bytes (FF blocks and FF bytes, KR33.28). The judge moves
up to 2 blocks, and ends one request with FF/FF by `04` after a block.
- **Write**: Keyer answers each block with `06`, or `15` for a bad character, a wrong LRC
  or a wrong end character. The `02` itself is always right. After a NAK the same block
  comes again. After the last ACK, or in place of a block, the master sends `04`.
- **Read**: after its `06` to the header Keyer sends the first block. The master answers
  `06`, `15` or `04`. `15`: the same block again, with no ACK before it (KR33.25, KR33.26).
  `06`: the next block; after the last one Keyer sends `04` and the master answers `04`.
  `04` in place of `06`: the request is over, Keyer sends nothing.
- After `04` or a time-out Keyer waits for the next enquiry. It need not count repeats.

## Times
| What | Limit |
|---|---|
| `uo5` high (it is 0 from reset) | within 100 us of the start, before anything else; then idle high |
| every edge inside a character Keyer sends | within 6% of a bit of its place, whole bit times after the start edge (this sheet's) |
| Keyer's answer to an enquiry | at least 32 bit times after the start edge of `05`; at most 3 ms after the end of that character |
| every other answer (ACK, NAK, a block, EOT) | at least 10.5 bit times after the start edge of the master's last character; at most 3 ms after its end |
| the first block of a read | 0 to 3 ms after the end of Keyer's ACK |
| idle between two characters of one message of Keyer | 0 to 11 bit times (this sheet's) |
| no header after an ACK of an enquiry, or a header that stops | one `04`, at least 600 ms after the end of Keyer's ACK, at most 800 ms after the end of the later of that ACK and the master's last character |

"End" is 11 bit times after the start edge. The source allows 800 ms or more for each answer
and 800 ms for the header (KR33.20); 3 ms and 600 ms are this sheet's. After the time-out's
`04` the master sends `04` (push nothing for it), then a new enquiry. No time-out later on.

The master: line high from the first cycle, first character 2 ms or more after the start; bit
rate within 1% of 19200; 0 to 2 bit times between characters (11 after a stop bit of 0); 1 ms
or more before each message (KR33.21); it never talks while Keyer sends.

## The program
- `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`. It must assemble with
  `keyerasm -D CLK_HZ=60000000`, `=50000000` and `=4000000`, and work at all three. The
  long runs, the error and time-out runs and the RTL run use 4 MHz (208.3 cycles a bit).
- `--check-timing` (no -D, 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line,
  even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed, thread 0 started by the host. At most 256 words if it fits
  (then it runs on any tile), up to 512 allowed (tile 0 only).

## What the judge does
It records both lines and decodes them itself, and also with sigrok's `uart` decoder. Runs
last up to 1 s of line time and hold one to six requests: short writes and reads at each
clock; blocks of 256; data full of control codes; headers and blocks with one fault of the
kinds above, repeated or given up; blocks refused once or twice; enquiries to leave
unanswered; time-outs with no header and with a cut one. The wire, the outbox and every time in
the table must be right. Not judged: ASCII mode, a zero-byte request, an enquiry without `04`.
