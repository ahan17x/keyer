# R2-24 `l3bus`: Keyer as a Philips L3-bus device (the control port of a UDA1341TS)
Ids `KR24.n` name the source of each fact: the UDA1341TS data sheet of 2002-05-16 unless said otherwise. "Judge"
marks a rule that is this sheet's own.

## Role
The L3 bus is the three-wire control bus of Philips audio chips. A microcontroller makes the mode line and the
clock; the data line goes both ways. **Your firmware is the device**: it takes address commands, stores the data
bytes written to it (hands them to the host), and drives the data line when its peak level is read. The judge is
the microcontroller.

## Pins (KR24.1)
| Line | Pin | Direction |
|---|---|---|
| L3MODE | ui3 (11) | input |
| L3CLOCK | ui4 (12) | input |
| L3DATA | uio4 (4) | both ways; input with pull-up while you do not drive it |

Logic levels only; the pads stand for the chip's own pins, no transceiver. The judge does not look at other
pins.

## The bus
- L3MODE and L3CLOCK are high when idle (KR24.8). Bytes are 8 bits, **bit 0 (least significant) first**
  (KR24.7). A bit is taken at L3CLOCK's rising edge (KR24.9).
- **Address command**: L3MODE low with 8 clock pulses (KR24.3). Bits 7 to 2 are the device address, bit 7 the
  most significant; yours is `000101` (KR24.5). Bits 1 and 0 are the transfer type (KR24.6):

| Bits 1, 0 | Type | Address byte | Direction |
|---|---|---|---|
| 0 0 | DATA0 | 0x14 | written to you |
| 0 1 | DATA1 | 0x15 | peak level, read from you |
| 1 0 | STATUS | 0x16 | written to you |
| 1 1 | not used | 0x17 | the judge never sends it |

- **Data transfer**: L3MODE high with 8 clock pulses, one byte (KR24.4). Between two bytes of one transfer
  L3MODE goes low for a short **halt** with no clock pulse and high again (KR24.11). So a low L3MODE is an
  address command if a clock pulse comes in it, and a halt if none does.
- The selection (address and type) stays for all following data bytes, over any number of halts, until the next
  address command (KR24.4). Any other address deselects you (KR24.5): from then on store nothing and drive
  nothing until your address comes again. Other devices' transfers, of all four types, are on the bus too. An
  address command may be followed by no data at all.
- **A byte is stored only after its eighth bit** (KR24.4). If L3MODE goes low after 1 to 7 bits of a written
  byte, drop those bits. The next window, after a halt or an address command, starts again at bit 0 (KR24.11;
  for a cut byte this is our reading of the figures). Cut bytes occur only in writes to you; address commands
  and read-outs always have 8 clocks, and no window has more than 8.

**Peak level read-out** (type DATA1). The microcontroller lets go of L3DATA before L3MODE rises, and gives 8
clock pulses per value. You put out, on successive clocks (KR24.10, Fig. 6): **clock 1: 0; clocks 2 to 7: PL0
(least significant) to PL5; clock 8: 0.** Each further data window of the transfer reads the next value.
Example: value 45 (`101101`) is 0 1 0 1 1 0 1 0 on clocks 1 to 8.

## Host interface
- **Inbox of thread 0**: peak level values, one byte each, 0 to 63, bits 7 and 6 zero. Each read-out gives the
  next value; none is lost, skipped or given twice, whatever traffic lies between. If there is no value left,
  the read-out gives 0 (KR24.20: reading resets the peak register; value 0 is minus infinity). A value that has
  been in the inbox for 20 us before the L3MODE fall of an address command must be used in that command's
  read-outs when its turn comes, also if earlier read-outs found none.
- The judge sends up to 67 values from cycle 0 on, refilling the inbox within 2 us of there being room; in one
  run it gives 3 more after the queue ran dry.
- **Outbox of thread 0**: for every stored byte two bytes, in the order of the bus: the address byte that
  selected you (0x14 or 0x16), then the data byte. Nothing else: nothing for read-outs, other devices, cut bytes
  or empty transfers. Example: DATA0 with 0xC5, 0xF3, then STATUS with 0x44 gives `14 C5 14 F3 16 44`. Do not
  interpret the data (any value 0 to 255 comes). Thread 1's outbox stays empty.
- The judge's host empties the outbox at once, except in the RTL run (below). All bytes must be out when the run
  ends.

## Timing: what the microcontroller gives you
Minima; most runs use exactly these, rounded up to a clock cycle, and no more (KR24.12 to KR24.18). There is no
maximum in the source; the judge's phases are at most 33 us.

| Phase | Min |
|---|---|
| L3CLOCK period / high / low (2 Mbit/s) | 500 / 250 / 250 ns |
| L3MODE change to first clock fall; last clock rise to L3MODE change | 190 ns |
| halt (L3MODE low) | 190 ns |
| L3DATA valid before the rising edge / after it | 190 / 30 ns |
| L3MODE high in an address command without data (judge) | 690 ns |

**Outside that 190 ns + 30 ns window the judge puts the opposite level on L3DATA** in most runs. 30 ns is 1.8
cycles at 60 MHz and 1.5 at 50 MHz (the judge holds for 2 cycles), and the pins have a two-cycle synchroniser
that delays all pins alike: take care when you sample.

## Timing: what you must give (true pad-to-pad times)
- In a read-out each bit is on L3DATA at most **180 ns after L3CLOCK's falling edge** and then does not change
  until the next falling edge; bit 8 until L3MODE falls. (The data sheet prints no output delay, so this number
  is `unverified`: it is read off Fig. 6, KR24.10.) At 250 ns low it leaves 70 ns to the rising edge.
- Drive L3DATA, both levels, push-pull (KR24.19) from at the latest 180 ns after the first falling edge until
  L3MODE falls. You may start driving when L3MODE rises in a DATA1 transfer; the level before the first bit is
  free.
- Let go of L3DATA at most **190 ns after L3MODE falls** (judge; the microcontroller drives it again from the
  first falling clock edge, at least 190 ns after L3MODE's fall). A halt of 190 ns may thus be driven through.
- At all other times (idle, address commands, writes, not selected) never drive it.

Times are cut down to whole cycles: 180 ns is 10 cycles at 60 MHz and 9 at 50; 190 ns is 11 and 9.

## Runs
- A recording starts at reset: `uo` pins 0, `uio` pins inputs with pull-ups. L3MODE and L3CLOCK are high from
  cycle 0 (the synchroniser shows 0 for the first two cycles). The first edge, an address command, comes 100 us
  after the start.
- Each run lasts 0.2 to 5 ms and ends 100 us after the last edge. Runs at 60 and 50 MHz: writes of 0 to 64 bytes
  at full speed; read-outs of 1 to 65 values; mixes with other devices; random phase lengths; cut bytes.
- Once on the RTL at 60 MHz: 3 values in the inbox before the start, 5 stored bytes; there the host needs up to
  2000 cycles per outbox byte.

## Rules
- The file is `l3bus.s`; it has the line `.equ CLK_HZ, 60000000`, and any time you need is derived from
  `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000` and `=50000000`.
- `keyerasm --check-timing` (without -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line,
  not even a waived one; waived WAITS are allowed.
- One tile. Both threads may be used; the host starts thread 0 only. At most 256 words if it fits (then it runs
  on any tile); up to 512 allowed (tile 0 only).
