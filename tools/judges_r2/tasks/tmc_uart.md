# R2-11 `tmc_uart`: a TMC2209 on Trinamic's single-wire UART

Write `tmc_uart.s`. Keyer is the **slave**: the UART side of a TMC2209 stepper driver. A master writes and
reads 32-bit registers over one wire; Keyer finds the baud rate, checks the CRC, passes writes to its host,
answers reads, counts writes. Ids (KR11.n) name facts from the TMC2209 datasheet Rev. 1.03. "Sheet's own"
marks a number or rule the source does not give.

## Pins (all logic levels, 1 = high)

| Pin | Use |
|---|---|
| uio4 (4) | the wire, `PDN_UART`: both directions, not inverted, idle high. A pull-up holds it high; the master drives it through a resistor, so your driver wins. Drive it **push-pull** (both levels) and only while replying |
| ui3 (11), ui4 (12) | your slave address, bit 0 and bit 1 (KR11.22): 0 to 3, constant from reset to the end of the run |

`uio0-3`, `uio5-7`, `uo2-7` are free for your own use and not looked at.
## Characters and rate

- 8N1, least significant bit first: start bit 0, eight data bits, stop bit 1 (KR11.1, 2).
- The rate is the master's choice, 9000 to 500000 baud (KR11.6), and may be new in **every** datagram.
  Nothing tells you: measure it. The first byte's low nibble is 0101, on the wire (start bit first)
  0 1 0 1 0, so from the falling edge of the start bit to the falling edge between bit 2 and bit 3 is
  exactly 4 bit times (KR11.5). Reply at the rate of the request (KR11.20).
- The master's edges are on the nearest clock cycle. Between datagrams its rate rises at will but never
  falls below a fifth of the last (KR11.6: not below 15 %).

## Datagrams (KR11.3, 4, 18, 20); bytes in the order sent

| | byte 0 | 1 | 2 | 3 to 6 | last |
|---|---|---|---|---|---|
| write, 8 bytes | sync | slave address | 0x80 + register | data, highest byte first | CRC |
| read request, 4 bytes | sync | slave address | register (bit 7 = 0) | - | CRC |
| reply, 8 bytes | 0x05 | 0xFF | register (bit 7 = 0) | data, highest byte first | CRC |

- sync: low nibble 0101. In the master's datagrams the high nibble is anything: ignore its value, but it
  is in the CRC. In a reply it is 0.
- CRC (KR11.12): x^8 + x^2 + x + 1, start value 0, over all bytes before it, each byte **LSB first**. The
  source's C code: for each bit `if ((crc >> 7) ^ (byte & 1)) crc = (crc << 1) ^ 0x07; else crc <<= 1;
  byte >>= 1;` in 8 bits. (The source also prints a one-line shift formula; it gives other values. Use
  the C code: Trinamic's own published driver agrees with it, KR11.16.) The CRC byte is then sent LSB
  first like any other.
- Examples (the source prints none; computed with its C code, hex): read IFCNT of slave 0 `05 00 02 8F`;
  read 0x12 of slave 1, high nibble A, `A5 01 12 C1`; write 0x00000200 to 0x03 of slave 2
  `05 02 83 00 00 02 00 3B`; reply 0x21000140 from 0x06 `05 FF 06 21 00 01 40 F9`.

## What you do

1. **Write** to your address, any register, CRC right: push five bytes to thread 0's outbox: byte 2 as
   received, then the four data bytes in wire order. Add 1 to IFCNT, an 8-bit count from 0 at reset that
   wraps from 255 to 0 (KR11.17).
2. A write to **register 0x03** (SLAVECONF) also sets SENDDELAY = data bits 11..8, the low nibble of the
   third data byte. Ignore the other bits. It is 0 at reset (KR11.11).
3. **Read request** to your address, CRC right: push one byte to thread 0's outbox, byte 2 as received
   (the register), and reply. Data: for **register 0x02** (IFCNT) 0, 0, 0, count (the zeros are the
   sheet's own); for any other register the next four bytes of thread 0's inbox, in that order. The host
   queues them from the start of the run, so they are there. Take them only for a read you answer. Reads
   do not change IFCNT.
4. The reply starts D bit times after the end of the request's last stop bit, D = 8 x (SENDDELAY | 1): 8 for
   0 and 1, 24 for 2 and 3, ... 120 for 14 and 15 (KR11.11).
5. Your driver goes on after the request's last stop bit has ended and no later than the reply's first
   start bit, with the line high until then, and goes off four bit times after the reply's last stop bit
   (KR11.15). You drive at no other time, also not after reset.
6. **Another address** (also 0xFF, other slaves' replies): no reply, nothing to the host, no count
   (KR11.19). A datagram's data bytes may look like a request to you; they are not one.

## Errors: no reply, nothing to the host, no count (KR11.7, 8, 9)

- **Wrong CRC**, on any datagram.
- **Pause**: more than 63 bit times between the start bits of two successive bytes: the datagram is dropped.
- **Glitch**: a low pulse shorter than 16 cycles of the IC's 12 MHz clock (KR11.10), 1.33 us, on the idle line.
- After each of these you take no new datagram until the line has been idle (high) for 12 bit times counted
  from the error; one that begins 2 to 6 bit times after it is lost whole, one after 14 or more is taken.
- The bit time for the 63 and the 12 is that of the last correct datagram (KR11.7). The judge makes
  errors only at that rate, after at least one correct datagram.

## What the judge's master does

- The line is high and quiet for 150 us after reset, then the first datagram, always a correct one.
- Inside a datagram successive start bits are 10 to 60 bit times apart; exactly 10 after a change of rate.
- From the end of a datagram's last stop bit to the next start bit it leaves at least: 4 bit times after a
  write to you; D + 110 after a read of you; 14 after a wrong CRC, a glitch, or a datagram for another
  slave (another slave's reply starts 24 after its request). (4, 110 and 14 are the sheet's own.)
- Errors made: 1 to 3 wrong bits, not in the sync nibble or bit 7 of byte 2; low pulses of 0.2 to 1.0 us; a
  datagram cut after 1 or more bytes, the next one 80 or more bit times after its last start bit; a write
  with one pause of 68 to 73 bit times between start bits, the first byte after it with low nibble 5, the
  next datagram 90 or more after its end; a correct datagram only 2 to 6 bit times after a wrong CRC or a
  glitch, which must be ignored, then 14 or more.
- Registers written: 00 01 03 04 07 10 11 13 14 22 40 42 6C 70; read: 00 01 02 05 06 07 12 41 6A 6B 6C 6F 70
  71 72 (hex; KR11.21). Data random, with 00000000 and FFFFFFFF.

## What the judge measures (bit time = the request's; tolerances are the sheet's own)

- Line: exactly the master's datagrams and your replies, right bytes, right CRC, no other edge. The outbox of
  thread 0: exactly the bytes above, in order, by the end of the run. Outbox 1 is not read.
- Reply start: D +- (1 + 0.03 D) bit times after the end of the request's last stop bit.
- Every edge of a reply character within 0.25 bit time of its place, counted from that character's start edge.
- Reply characters: start edge to start edge 9.7 to 12 bit times.
- Driver: once per reply. "Four bit times" is 3 to 5, from 10 bit times after the last start edge.
- At 60 and 50 MHz: mixed traffic at 500000 and 115200 baud, all addresses; 9000, 9600, 19200, 38400, 57600,
  115200, 250000, 500000 baud; changing rates; all SENDDELAYs; 262 writes 4 bit times apart at 500000
  baud; the errors. Runs last 1.2 to 62 ms and end 6000 cycles or more after the last reply's slot. One
  RTL run at 60 MHz, 250000 baud: there the host needs up to 2000 cycles to fetch a byte.
- A recording starts at reset: `uo` pins 0, `uio` pins inputs with pull-ups, so the wire is high.
## Rules for the file

- `.equ CLK_HZ, 60000000`; every time not measured on the wire is derived from `CLK_HZ`; the file assembles
  with `keyerasm.py -D CLK_HZ=60000000` and `-D CLK_HZ=50000000`.
- `keyerasm.py --check-timing` (no `-D`, 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, not
  even a waived one. Waived WAITS lines are allowed; `period?` (a period measured at run time) is no fault.
- One tile; the host starts thread 0 at word 0, thread 1 is yours to start. At most 256 words if it fits (it
  then runs on any tile), else up to 512 (tile 0 only).
