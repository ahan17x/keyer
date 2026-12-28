# R2-9 `avsbus`: Keyer as an AVSBus target

AVSBus (PMBus Specification Part III, rev. 1.4.1) lets a processor set its own supply voltage. Write `avsbus.s`: Keyer is the **target**,
a voltage regulator with one rail, in 3-wire mode. The judge plays the **controller** (it makes the clock and starts every frame) and the
regulator's **host**. "KR9.n" are fact ids; "device" marks this sheet's own choices.

## Pins and clock
| Line | Pin | |
|---|---|---|
| AVS_Clock | `ui3` (11) | in; low when suspended, so its first edge rises (KR9.10) |
| AVS_CData | `ui4` (12) | in; 1 whenever the controller sends nothing (KR9.11) |
| AVS_TData | `uio4` (4) | out; drive it push-pull, always, from the first clock on (KR9.47) |

Plain logic levels; a level shifter outside the chip makes the bus voltage (KR9.50). Nothing is connected to the other pins: use them as
you like, the judge ignores them.

- Both sides **change data at the rising clock edge and read it at the falling edge** (KR9.9).
- Clock period tp: 8 to 10 us. 10 us is the source's longest (KR9.4); a target states its shortest (KR9.45), ours is 8 us (device). High
  at least 40 % and low at least 30 % of tp (KR9.5, KR9.6). Every period and duty in these ranges occurs, also changing from clock to
  clock: follow the edges, not a timer.
- AVS_CData is steady from 10 % of tp before each falling edge to 10 % after it (0.8 us at 8 us), no more (KR9.8).
- **AVS_TData changes 0 to 15 % of tp after a rising clock edge** (KR9.7; 1.2 us at 8 us, 1.5 us at 10 us) and at most once a clock. It
  changes at no other time, except for the alert below.

## Sub-frames
A sub-frame is 32 bits, each field most significant bit first, in this order (KR9.2, KR9.3, KR9.18 to 22):

| | fields (bits) |
|---|---|
| controller | start `01` (2), Cmd (2), Group (1), Type (4), Select (4), Data (16), CRC (3) |
| reply to a write | Ack (2), `0`, Status (5), 21 ones, CRC (3) |
| reply to a read | Ack (2), `0`, Status (5), Data (16), 5 ones, CRC (3) |
| Status Response Frame | prefix (2), `0`, Status (5), 21 ones, CRC (3) |

- **CRC** (KR9.24, KR9.25): remainder of the first 29 bits for x^3 + x + 1, register 000 at the start. Shifted through all 32 bits, a good
  sub-frame leaves 000.
- On an idle bus the first 0 read on AVS_CData begins a sub-frame (KR9.19); the next bit is always 1.
- **The reply starts at the clock right after the sub-frame's last bit** (KR9.2). In those 32 clocks AVS_CData is either all ones or
  carries the next sub-frame (KR9.43): receive and send at the same time. A new sub-frame starts with the reply's first bit or after its
  last bit, never inside it.
- A sub-frame that starts when no reply is being sent is met by the **Status Response Frame**, bit for bit in the same 32 clocks (KR9.18).
  Its prefix is 11, which is simply the idle level, or 00 after an alert.
- When it sends nothing AVS_TData is 1 (KR9.12), also from reset to the first clock (the pull-up holds it until you drive it). The
  controller gives at least one clock more after the last bit of a reply before it suspends the clock, so the line returns to 1 at a
  rising edge. The clock may also run on an idle bus.

## Registers and commands (Group 0)
| Type | Name | Read (Cmd 11) | Write (Cmd 00) | at reset |
|---|---|---|---|---|
| 0000 | voltage, mV (KR9.31) | Select 0 | Data 600 to 1500, both included | 900 |
| 0001 | transition rate (KR9.33) | Select 0 | any Data | 0x0A0A |
| 0100 | voltage reset (KR9.34) | no | Data is 0 (always sent so): voltage = 900 | |
| 1110 | status (KR9.35) | Select 0 or 15 | clears each bit whose Data bit is 1 | |
| 1111 | version (KR9.37) | Select 15 only: 0x0001 | no | |

- Writes take Select 0 (the rail) or 15 (all rails, KR9.29). The limits and reset values are the device's.
- **The status word W** (16 bits, 0x8400 at reset) comes from the host: bit 15 VDone, 14 OCW, 13 UVW, 12 OTW, 11 OPW, 10 AVS_Control, 9
  Stts1, 8 Stts2, 7:0 manufacturer bits. (Bits 10:8 are this device's private use of three reserved bits.) A status read gives W with bits
  10:8 as 0 (KR9.49); a status write never changes bits 10:8. A voltage write or voltage reset that is done clears VDone (KR9.36); only
  the host sets it again.
- **Status (5)** is VDone, StatusAlert, AVS_Control, Stts1, Stts2 (KR9.39); StatusAlert is 1 if any of W's bits 14:11 or 7:0 is 1
  (KR9.40). The reply to a write that itself changes these bits may show them before or after.

**Ack**, the first that applies (KR9.16), with the action done only for 00:
1. `10`: bad CRC (KR9.15). The rest of the sub-frame means nothing.
2. `11`: cannot be done: Cmd 01 or 10, Group 1, any other Type (KR9.28), Select or direction, or a voltage outside the limits (KR9.32).
   Cmd 01, "write and hold", is optional (KR9.41) and not in this device.
3. `01`: a write while AVS_Control is 0 (KR9.38). Reads always work.
4. `00`: done. The next sub-frame already sees the new values.

With an Ack other than 00 there is no read data: send ones. (The judge takes any level in the 16 data bits of a refused read, of Cmd 10
and after a bad CRC, not in the rest.)

**Resynchronisation** (KR9.13, KR9.14). Count the consecutive clocks with AVS_CData at 1, always, also inside a sub-frame. A 0 resets the
count, and so does the end of a sub-frame with a good CRC. At 34 (that falling edge) drop whatever is being received or sent: from the
next rising edge AVS_TData is 1, and a start code may begin at that very edge, met by a Status Response Frame. The judge stops in the
middle of a sub-frame, sometimes with a pause of 50 us, sends 34 to 60 ones and goes on with good frames. The ones fill up the broken
sub-frame, so the target answers it like any other bad one until the 34th. The same rule cuts the reply to a bad sub-frame that ended in
ones. No bus timeout is wanted (KR9.46).

## Host interface (thread 0)
- **Inbox**: status words, two bytes each, high byte first, replacing W. One word may be in the inbox at reset. Later ones come only while
  the clock is suspended, at least 20 us after its last falling edge and about 100 us or more before the next rising edge; the two bytes
  come about 64 cycles apart.
- **Alert** (KR9.17). If the new word has StatusAlert = 1, AVS_TData goes to 0 within 20 us of the second byte (within 100 us of reset for
  a word that is there at reset) and stays 0 until the next sub-frame has started, also over up to 20 idle clocks before it. That
  sub-frame's Status Response Frame has the prefix 00, and the alert is over. A word with StatusAlert = 0 raises no alert.
- **Outbox**: for each write that is done (Ack 00), three bytes: `Type << 4 | Select`, Data high, Data low, as received, in order. Nothing
  else. A run ends 300 us after the last clock.

## Worked frames
From reset, sent back to back. The source prints no frame; TI's TPS53676 data sheet prints 0x40001907 (800 mV to rail 0), reply
0x04FFFFFF, and the reply 0x141086F8 to a read (KR9.26, KR9.27), which use the same CRC.

| controller | reply | |
|---|---|---|
| (during the first) | 0xD4FFFFF9 | Status Response Frame, prefix 11, status 10100 |
| 0x40001F45 | 0x04FFFFFF | voltage = 1000; VDone now 0 (shown "after") |
| 0x7007FFFA | 0x0403E8FE | read voltage |
| 0x40001F44 | 0x84FFFFFC | bad CRC |
| 0x40002EE8 | 0xC4FFFFF8 | 1501 mV refused |
| 0x77FFFFFD | 0x040001FB | read version; the outbox has had `00 03 E8` |

## Rules
- File `avsbus.s`, `.equ CLK_HZ, 60000000`, every time constant derived from `CLK_HZ`. It must assemble with `keyerasm -D CLK_HZ=60000000`
  and `=50000000`; `--check-timing` (no -D, 60 and 50 MHz) exits 0 with no LATE, UNBOUNDED or LIMIT line, not even a waived one (waived
  WAITS lines are allowed).
- One tile, both threads allowed; the host starts thread 0 only. At most 256 words if it fits (any tile), else up to 512 (tile 0).
- A recording starts at reset, when `uo` pins are 0 and `uio` pins are inputs with pull-ups. Clock low and AVS_CData high from then on;
  the first clock edge comes 150 us later. Runs last 3 to 35 ms with 7 to 90 sub-frames, at 60 and 50 MHz.
