# psi5: a PSI5 sensor, synchronous mode, that answers commands

Write `psi5.s`: Keyer is a sensor on a PSI5 bus (PSI5 V2.1, mode "P", 125 kbit/s). The ECU sends a sync pulse
every 500 us; after each pulse the sensor sends one Manchester coded data frame in its time slot. The ECU also
sends commands by leaving pulses out ("tooth gap" method); the sensor carries them out and answers.
(KR31.n: a row of the judge's fact list; everything you need is here.)

## Pins
- **ui3 (pin 11), in**: the supply voltage through a comparator, 1 during a sync pulse (KR31.2).
- **uo5 (pin 21), out**: 1 = the sensor draws the higher current, 0 = the quiescent current (KR31.1).
  Levels, slopes and the current sink are a transceiver's work outside the chip (KR31.6). uo5 is 0 whenever no frame
  is being sent, also before the first pulse. No other pin is looked at; you may use free ones between threads.

## Host
Into thread 0's inbox, all from the start of the run (a byte every 64 cycles while there is room):
1. `addr`: this sensor's address, 1 to 6.
2. bits 4:0 `k`, the payload length, 10 to 28; bit 7: 1 = CRC, 0 = parity; bits 6:5 are 0.
3. and 4. `NS`, low byte first: the start of the frame, in units of 0.5 us after the pulse, 93 to 700.
5. Then payloads, four bytes each, low byte first, the `k` bits in the low end, the rest 0. Any number, also none.
Out of thread 0's outbox: three bytes for each command answered (below), nothing else. Thread 1's stays empty.

## The ECU's pulses
- Periods of fixed length, 495 to 505 us (one value a run) (KR31.24, KR31.29, KR31.30). The first begins 1 ms after
  the start of the run or later. In a period, ui3 rises 0 to 7 us after its begin (it differs from pulse to
  pulse, KR31.31) and falls 16 to 35 us after its begin (KR31.27, KR31.28). A period without a pulse stays 0.
- A pulse is a 1, a missing pulse a 0 (KR31.24). A run starts with at least three pulses; never more than 13 are
  missing in a row.

## The sensor's frame (one after every pulse, none in a period without one, KR31.3)
- S1 S2 = 0 0, then D0 .. D[k-1] (least significant first), then the check (KR31.11, KR31.13).
- Each bit takes TBit; in its middle the line **rises for a 0 and falls for a 1** (KR31.4). So a 0 is low, high; a 1
  is high, low. After the last bit the line is 0.
- Check with parity: one bit P that makes the number of ones in D and P even. With CRC: C2, C1, C0, in this order
  (KR31.14, KR31.16). CRC (KR31.15): c0 = c1 = c2 = 1; for each data bit b in the order sent, then for three 0
  bits: (c0, c1, c2) = (b xor c2, c0 xor c2, c1). S1 and S2 are not in it.
- Examples: k = 10, parity, 0x1E7: `00 1110011110 1` (KR31.12). k = 16, CRC, 0xAD2C: `00 0011010010110101 100`
  (KR31.17). CRC (C2 C1 C0) of 10-bit 0x000: 110, 0x0CC: 011, 0x1F4: 010, 0x3FF: 100 (KR31.36).
- What it carries: in a response period the response; else the host's next payload; with no payload left in the
  inbox, Sensor Ready 0x1E7. Payloads go out in order, none lost, none twice; Sensor Ready only when the host has
  sent all it had (the judge's host keeps the inbox filled until then).
- **Codes** (0x1E7 and those below) are 10 bits: they are D[k-10] .. D[k-1], the top ten bits of the payload; the
  bits below them are free (the judge ignores them, but the check covers them) (KR31.19, KR31.39).

## Times (one clock cycle of rounding is allowed on each)
- TBit, the mean over a frame from the middle of S1 to the middle of the last bit: 7.6 to 8.4 us, aim at 8.0 (KR31.7).
- From the middle of a bit to the middle of the next: that frame's mean TBit within 1% (KR31.8).
- An edge between two middles comes at 47 to 53% of the way from one to the next; the fall after a last bit 0, 47 to
  53% of TBit after its middle (KR31.9).
- The begin of S1 (half a TBit before its rising edge) comes 0.95 NS to 1.05 NS + 3 us after the rising edge of ui3
  (NS in us) (KR31.10, KR31.31, KR31.33). For NS = 46.5 us: 44.175 to 51.825 us.
- A frame always ends before the next pulse can begin. With k = 10: slots at NS = 46.5, 186 and 340 us.

## Commands (KR31.20 to KR31.23, KR31.35, KR31.37, KR31.41)
One bit a period. Start condition: **at least five 0s, or at least 31 1s**, in a row; then the start bits 0 1 0
(so before the 1 of the start bits: at least six periods without a pulse, or 31 pulses and one period without). The count of 1s runs over
all pulses since the last missing one, also those of an earlier command, its response and the first of a run. Without the
start condition it is no command: the judge also sends such frames after only four 0s in all, or 30 1s.
After 0 1 0 come groups of three bits (the last may be shorter), each with a **sync bit 1 before it** (S):
- **short**, 15 bits: `010 S A0A1A2 S F0F1F2 S C2C1C0`, if A = 0 or 7, or F2 = 1;
- **long**, 29: `010 S A0A1A2 S F0F1F2 S X0X1D0 S D1D2D3 S D4D5D6 S D7C2C1 S C0`, else if F1 = 1;
- **xlong**, 37: `010 S A0A1A2 S F0F1F2 S X0X1X2 S X3X4X5 S X6X7D0 S D1D2D3 S D4D5D6 S D7C2C1 S C0`, else.
A = address, F = function, X = register, D = data, all least significant bit first. The CRC is the one above over
A, F, X, D in this order, without start and sync bits. Example, A = 1, F = 4: `010 1 100 1 001 1 000`.
During a command, pulses get their data frame as always. The response stands in the 2 (short) or 3 (long, xlong)
periods after the last bit, which always have pulses: **RC, RD1** or **RC, RD1, RD2**.
RC = 0x1E1 (o.K.) or 0x1E2 (Error). RD1, RD2 = 0x210 + a 4-bit value (KR31.40, unverified: this sheet's reading).
Commands with A = `addr` or A = 7 are answered. All others (also A = 0) are not: data frames go on, no report.

| A | F | Command | RD1, RD2 if o.K. |
|---|---|---|---|
| 7 | 0 | Run (short) | 0 |
| addr | 4 | clear registers 0 and 1 (short) | 0 |
| addr | 2 (long), 0 (xlong) | read register X; D is sent but means nothing | bits 3:0, bits 7:4 of the register |
| addr | 3 (long), 1 (xlong) | write D to register X | bits 3:0, bits 7:4 of the value written |

Registers of 8 bits: 0 and 1 can be written and are 0 after reset; 2 is always 0x4B, 3 always 0x06.
Errors (KR31.25, KR31.26): RC = Error, RD1 = number, RD2 (if there is one) = 0; the command has no effect:
- 1: a sync bit after F is 0 (any S from the one that follows F2 on);  2: the CRC is wrong;
- 4: A = addr and F = 5, 6 or 7, or A = 7 and F not 0;  5: X above 3;  6: a write to X = 2 or 3.
If several apply, the lowest number is sent (a wrong bit in X can also put X above 3).
The judge puts at most one wrong bit into a command (errors 1 and 2), never in the start bits, A, F or the first two
sync bits, and never five 0s in a row inside a frame. A new start condition may begin right after a response.
Report to the outbox for each command answered: `A | F << 3`, plus 0x40 if RC was Error; X; D (as received; 0 and 0
for a short command). Its bytes are due by the end of the period after the last response period.

## Rules
- `.equ CLK_HZ, 60000000`; all timing derived from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000` and
  `=50000000`; `--check-timing` (no -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, not even a
  waived one (waived WAITS lines are allowed).
- It must also assemble and run with `CLK_HZ=10000000` (long tests and the RTL run); there NS is 372 (186 us) or more.
- One tile, both threads allowed, thread 0 started by the host; 256 words if it fits, up to 512 allowed (tile 0 only).

## What the judge does
It plays host and ECU, records both pins from reset (uo5 is 0 then) and decodes uo5 from its edges alone. Runs last 14 to
350 ms: 60, 50 and 10 MHz, NS from 46.5 to 340 us, k = 10 to 28, both checks, random payloads and commands with the
faults above. It checks every rule of this sheet: each frame and response, the times, the reports, and that no frame comes
without a pulse. The RTL run: 26 periods at 10 MHz, 16 bytes in the inbox (three payloads), one short command.
