# R2-30 `uni_o`: a UNI/O serial EEPROM (Microchip 11XX)

Write `uni_o.s`: Keyer is the **slave**, a Microchip 11XX EEPROM at device address `0xA0`, on the one-wire bus SCIO.
The judge's master (sometimes with a second slave) is on the pin. Ids in brackets are rows of the judge's fact list,
from the data sheet DS22067J. The memory array is the host's: read data comes from the inbox, what is written goes to
the outbox. Line code, clock recovery, acknowledge, commands, STATUS and the write cycle are yours.

## Pin
`uio4` (pin 4) is SCIO, both ways, with a pull-up. Drive your own bits **high and low** (push-pull, not open-drain)
[KR30.36] and release the pin (output enable off) all other time. Released by all, the line is 1.

## Line code [KR30.1 to .5]
- Manchester: a **0 is high then low, a 1 is low then high**; the edge is in the middle of the bit. Most significant bit first.
- The master chooses the bit rate, **10 to 100 kbit/s**, anew in every command; you take it from the header.
  1 UI = one bit period.
- **Start header** [KR30.6, .7]: SCIO is high for at least 10 us, low for at least 5 us, then the bits `0 1 0 1 0 1 0 1`
  (0x55), then a MAK, then one bit period in which **no slave drives** [KR30.13]. In half bits after the low pulse:
  `10 01 10 01 10 01 10 01 | 01 | released`. The rise that starts bit 0 and the fall that starts the MAK are 8 UI apart.
- After the header come bytes with no gap. Each byte is 8 data bits, a bit from the master (**MAK = 1**: go on;
  **NoMAK = 0**: end), a bit from the slave (**SAK = 1**; **NoSAK = not driven**, no middle edge) [KR30.10 to .12].
  So a byte takes 10 UI, and your SAK starts half a UI after the middle edge of the MAK/NoMAK.
- Example, address 0xA0: `01 10 01 10 10 10 10 10 | 01 (MAK) | 01 (your SAK)`.

## Modes [KR30.8, .9, .17 to .19]
- **Standby pulse**: SCIO high for 600 us or more. It resets the bus state whatever came before (a half command is
  dropped) and you wait for a header. Many are exactly 600 us; other highs on the line are at most 200 us.
- After reset (power-up): ignore everything until SCIO has gone from low to high and a standby pulse has followed.
- After any NoSAK of yours (header excepted), or a missing MAK: **Idle**, ignore the line, headers too, until a standby pulse.
- After NoMAK + SAK the next header may come at once: SCIO is high for only 10 us after the SAK bit, then low for 5 us.
  A standby pulse may come instead. Your STATUS bits and the write cycle live on through standby pulses.

## Commands [KR30.14 to .28]
First byte: device address. `0xA0`: SAK, with MAK or NoMAK (with NoMAK the command is over, a valid end). Any other: NoSAK, Idle.
Second byte: the command. "rx" bytes are sent by you, each then has MAK/NoMAK from the master and SAK from you.

| code | command | after it | must end with NoMAK |
|---|---|---|---|
| 03 | READ | address high, address low, then rx array bytes | after any rx byte |
| 06 | CRRD | rx array bytes | after any rx byte |
| 6C | WRITE | address high, address low, then 1 or more data bytes from the master | after any data byte |
| 05 | RDSR | rx STATUS, again and again, fresh each time | after any rx byte |
| 6E | WRSR | one byte from the master: bits 3:2 become BP | after that byte |
| 96, 91 | WREN, WRDI: set, clear WEL | nothing | after the code |
| 6D, 67 | ERAL, SETAL (the host clears or sets the array) | nothing | after the code |

**NoSAK, then Idle**, and nothing executed or reported for that byte:
- a code not in the table; 03, 06, 6C, 6E, 6D or 67 while a write cycle runs;
- a MAK where the table wants the NoMAK (after 96, 91, 6D, 67, after WRSR's byte);
- a NoMAK earlier than the table allows (after 03, 06, 6C, 05, 6E, after an address byte);
- a bit without a middle edge in the byte: the judge holds one bit, any one, all high or all low; the bits after it keep
  their time. Or no MAK/NoMAK edge at all: SCIO is then held high from the end of the byte's last bit until a standby pulse is done.

**STATUS**: bit 0 WIP (write cycle runs), bit 1 WEL, bits 3:2 BP, bits 7:4 zero. All 0 after reset. Take it for an rx byte
at most 3 UI before that byte starts.
**Write cycle**: WRITE, WRSR, ERAL and SETAL ending with NoMAK + SAK start one if WEL is 1. It lasts **1.2 to 2.0 ms**
from the end of the NoMAK bit (the source allows up to 5 ms [KR30.29]), on the clock, whatever the line does. WIP reads 1
in it and 0 after it; WEL is 0 after it (in it, WEL is not judged [KR30.38, unverified]). BP reads the new value from the start.
With WEL = 0 the four are acknowledged in the same way and start nothing [KR30.37, unverified: the source does not list
it as a NoSAK]. A command that was given up or refused leaves WEL, BP and the array alone.
The judge sends no array write (6C, 6D, 67) while BP is not 0, and no WREN or WRDI in a write cycle. In one it sends RDSR, and
at most one refused command.

## Host interface (thread 0; the host starts thread 0 only)
**Inbox**: the array bytes for READ and CRRD, in the order you send them, one per rx array byte. The host queues all of them
at the start (16 in the inbox, more as you take them). You may take a byte early; the next READ or CRRD then uses it.
A byte you have sent is used up, also when its MAK never comes.
**Outbox**: pairs of bytes, in this order as things happen. The host needs up to 2000 cycles per byte.
- `01 cc` when you SAK the command code cc;
- `02 bb` when you SAK a byte bb from the master after the code (address bytes, data, WRSR's byte);
- `04 ss` when you SAK after a NoMAK (after the `01` or `02` of that byte, if any): ss = STATUS then, the command executed.
  So ss bit 0 = 1 after a WRITE tells the host to commit it.
Device address and rx bytes are not reported; a NoSAK reports nothing. The last report is due 200 us after the last SAK of a run.
Example: WREN gives `01 96 04 02`; WRITE of 5C at 0x0123 gives `01 6C 02 01 02 23 02 5C 04 ss`, ss = 01 or 03.

## Tolerances
- **Your edges** [KR30.34]: every middle and boundary edge of your bits within **±0.25 UI** of the master's grid, no other
  edge between them. You drive from at most 0.25 UI after your bit(s) start (not more than 0.25 UI before) to at most 0.25 UI
  after they end (not more than 0.25 UI before). After the SAK that ends a command release within **5 us**, if that is less.
- **The master's edges** [KR30.31 to .33, .35]: in some commands each edge after the header is up to 0.06 UI off the grid
  given by the last MAK edge; in others the frequency moves by up to 0.5 % per byte, to as much as 5 % off the header's, with
  exact edges. 5 % over the 10 UI between two MAKs is half a bit: follow the period from MAK to MAK, not only the phase. In
  these runs your limit is **±0.20 UI** instead of ±0.25. The header is always exact.

## What the judge does
It records SCIO and your output enable, decodes the line from its edges alone, and compares every command with the rules
above: bytes, SAKs, your data, STATUS, the reports, your edges, and that you never drive when it is not your bit (also
while another slave, 0xA1, answers the master with data that contains 0x55 and 0xA0). Commands have 1 to 44 bytes.
Runs last 9 to 23 ms; the RTL run 2.6 ms (a READ, a WREN, a WRITE at 100 kbit/s).
A recording starts at reset, with `uio` pins as inputs with pull-ups. The master pulls SCIO low from the first cycle for 20
to 130 us, then high for the first standby pulse (once with a header before it, to be ignored). Be ready 20 us after start.

## Rules for the file
- `uni_o.s`, with `.equ CLK_HZ, 60000000` and all timing derived from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000`
  and `=50000000`; `--check-timing` (no -D, and at 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, even a
  waived one (waived WAITS lines are allowed). The judge runs both clocks.
- One tile; both threads allowed; thread 0 is started by the host at word 0, thread 1 only by you (its PC is 0 too). At most 256
  words if it fits, up to 512 allowed (tile 0 only).
- Spikes, slopes and levels (KR30.36) are a buffer's business outside the chip; the judge's edges are clean.
