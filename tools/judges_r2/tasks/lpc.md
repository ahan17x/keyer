# R2-17 `lpc`: a Low Pin Count (LPC) bus host
Write `lpc.s`: Keyer is the **host** of an LPC bus (Intel LPC Interface Specification 1.1) and also the system's
source of LCLK and LRESET#. It gets commands from its inbox, runs one bus cycle for each, and reports the result.
A Python model of a peripheral answers on the pins. Fact ids (KR17.n) are given for your comments.

## Pins
| Signal | Pin | |
|---|---|---|
| LAD[0] to LAD[3] | uio4 to uio7 (4 to 7) | bidirectional, push-pull, pull-ups outside: floating reads 1 (KR17.36) |
| LCLK | uo5 (21) | the bus clock, made by you |
| LFRAME#, LRESET# | uo6 (22), uo7 (23) | both active low |

A nibble's bit k is on LAD[k]. The pads stand for the 3.3 V bus signals. At reset the `uo` pins are 0 and the
`uio` pins are inputs, so the recording starts with LRESET# low, LCLK low, LFRAME# low and LAD floating.

## The clock
The bus clock is nominally 33 MHz, but every PCI-clocked component must work at any frequency from DC to 33 MHz
(KR17.1, KR17.3). You make LCLK, so you choose it. **This task covers LCLK periods from 4 core cycles to 1000 ns
(1 MHz to 15 MHz at a 60 MHz core clock)**; nothing faster is asked for.
- Period (rising edge to rising edge) at least 4 core cycles; high at least 11 ns, low at least 11 ns (KR17.4).
- From the first rising edge with LFRAME# low to the end of the cycle (its last TAR clock, or the abort's last
  clock with LFRAME# low) every period is at most 1000 ns. Periods need not be equal.
- Between cycles LCLK may run on or stop, and it may stop **low only** (KR17.32): no high phase over 1000 ns, ever.

**A clock** below is one LCLK period; its value is what the line holds at the rising edge that **ends** it
(KR17.5). Let c be the first core cycle in which the LCLK pad is high.
- *You drive.* LFRAME#, LAD and LAD's direction change at least 2 ns after a rising edge and at least 9 ns before
  the next (7 ns setup, 2 ns skew; KR17.6, .7, .9). On the core's grid: never in cycle c itself, any other cycle
  is good. For LAD this is checked at the rising edges where the host's value is sampled. (PCI also asks for a
  clock-to-output of at most 11 ns; no edge on the core's grid can meet it, and it is not asked for here.)
- *The peripheral drives.* It samples at c. Its new value is on the pads from cycle c or c + 1 (random); in the
  second case LAD holds a random nibble in cycle c. Its old value is good up to cycle c - 1. So the pad level you
  use must be that of a cycle from c + 1 to the last one before the next rising edge.

## Reset
- LRESET# is low from the start and rises exactly once, at most 300 us after the start.
- LCLK runs, with every period (and the last edge to LRESET#'s rise) at most 1000 ns, from its first rising edge
  until LRESET# rises, for at least 100 us (KR17.11). At all those rising edges LFRAME# is high; LAD is never
  driven while LRESET# is low (KR17.13).
- At least 5 rising edges of LCLK between LRESET#'s rise and LFRAME#'s first fall (KR17.12).

## Commands (thread 0's inbox) and answers (thread 0's outbox)
| Command bytes | Cycle |
|---|---|
| `00` AH AL | I/O read of the 16-bit address AH:AL |
| `02` AH AL D | I/O write of the byte D |
| `04` A3 A2 A1 A0 | memory read, 32-bit address, A3 most significant |
| `06` A3 A2 A1 A0 D | memory write |
| `D`i B1 B2 B3 B4 | firmware memory read; i is IDSEL; B1..B4 hold, high nibble first, the 7 address nibbles (most significant first) and then MSIZE |
| `E`i B1 B2 B3 B4 D0 .. | firmware memory write; the N data bytes follow, lowest address first |

MSIZE to N: 0 is 1 byte, 1 is 2, 2 is 4 (read or write); 4 is 16, 7 is 128 (read only) (KR17.24). Nothing else is
sent; addresses are aligned to N. Answer to each command, in order: `00` (ended with READY) or `0A` (ended with
ERROR), followed for a read, in both cases, by its N data bytes, lowest address first; or the single byte `FF` if
the cycle was aborted. Send nothing else.
Commands arrive during reset too, one byte every 64 core cycles while the inbox has room (up to 120 bytes queue),
so collect a whole command before its cycle starts. The outbox is emptied at once, except in the RTL run (below).
Start each cycle within 20 us of the later of its command's last byte, the end of the cycle before and the reset.

## The cycles (KR17.14 to KR17.24)
One nibble a clock. H: you drive, P: the peripheral drives. LFRAME# is low during START and high for the rest.

| Clocks | Field | |
|---|---|---|
| 1 | START (H), LFRAME# low | `0000`, or `1101` firmware read, `1110` firmware write. LFRAME# may be low for more clocks; only the last value counts |
| 1 | type (H) | `0000` I/O read, `0010` I/O write, `0100` memory read, `0110` memory write. Firmware cycles: IDSEL instead |
| 4, 8 or 7 | address (H) | I/O 4, memory 8, firmware 7 clocks, most significant nibble first |
| 1 | MSIZE (H) | firmware cycles only |
| 2N | data (H) | writes only: each byte **low nibble first** (N = 1 except in firmware cycles) |
| 2 | TAR | first clock: you drive `1111`; second clock: you have let go of LAD (floating at least 9 ns before the rising edge that ends it) |
| 1 or more | SYNC (P) | see below |
| 2N | data (P) | reads only, low nibble first, no gaps, also after ERROR |
| 2 | TAR | first clock: P drives `1111`; second clock: it floats |

You drive all four LAD pins at every H clock and none of them from the second TAR clock until after the rising
edge that ends the last one; from then on LAD is yours, driven or floating, and the next START may follow.
Example, I/O read of 0x03F8 giving 0x5A: LAD = 0 (LFRAME# low), 0, 0 3 F 8, F, F (floating), 0, A 5, F, F: 13 clocks.
I/O write of 0xE1 to 0x0080: 0, 2, 0 0 8 0, 1 E, F, F, 0, F, F.

**SYNC values** (KR17.20, .25, .26, .29, .30):
- `0000` READY ends the field. `1010` ERROR ends it too: the cycle goes on as with READY, and the answer is `0A`.
- `0101` short wait: up to **8** clocks of it are normal. When you have sampled a **9th**, abort.
- `0110` long wait: no limit (the judge sends up to 300); never abort because of it.
- Anything else, `1111` (nobody drives) included, is undefined: **one or two** such clocks at the start of the
  field are ignored; at the **third in a row**, abort. `1001` is never sent (KR17.31).

A peripheral uses one wait value in a cycle. The judge uses none, waits, late starts, ERROR on I/O and memory
cycles, silence, and an endless `0101` or reserved value. A firmware write that is answered gets one READY.

**Abort** (KR17.27, .28, .39): LFRAME# goes low; the first rising edge that samples it low comes 1 to 8 clocks
after the rising edge of the deciding SYNC clock. It stays low for at least 4 clocks (4 is enough). The peripheral
lets go of LAD after the first of those rising edges (cycle c), so do not drive LAD before cycle c + 2; drive
`1111`, on all four pins, by the 4th rising edge with LFRAME# low and at all later ones. Then LFRAME# is high for at
least 1 clock, with a rising edge, before a next START and before the run ends. Never abort without one of the two reasons.

## Rules for the program
- `.equ CLK_HZ, 60000000`; derive all timing from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000`
  and `=50000000`. `--check-timing` (no -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line,
  even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed, thread 0 started by the host. At most 256 words if it fits (then it runs on any
  tile), up to 512 allowed (tile 0 only).

## What the judge does
At 60 and 50 MHz it sends lists of 7 to 27 commands of every kind (random addresses, data, IDSEL and sizes, and
the corners), decodes the pins on LCLK's rising edges, and compares cycles and answers with what was commanded. It
measures every limit above (the 20 us only through the run's length) and edits the recording to see that errors
show. A run lasts at most 320 us, plus for each command its clocks at 1000 ns and 25 us, and ends 40 us after the
last expected answer byte: end a cycle or abort within 30 us of its last answer byte. The RTL run (60 MHz, 45000
cycles) has 4 commands, 15 bytes, in the inbox before the start: I/O write, I/O read, memory read, unanswered I/O
read; its host may take 2000 cycles to fetch a byte.
