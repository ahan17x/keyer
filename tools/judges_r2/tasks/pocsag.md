# pocsag: a paging encoder and a pager (Radio Paging Code No. 1, "POCSAG")

Write `pocsag.s` for one Keyer tile. It does two independent things at the same time:
**encoder**: it turns pages from the host into whole transmissions on uo5, keying the radio
with uo6; **pager**: it listens on ui3 and reports the pages for one identity in an outbox.
POCSAG is one-way, so nothing is answered on the air. Sources: Rec. ITU-R M.584-2 Annex 1
(the code), M.539-3 (the rate); ids KR34.n. "Our rule" marks what the sources leave open.

## Pins (logic levels; a radio outside the chip makes the FSK)
| Pin | Signal |
|---|---|
| uo5 (21) | transmit data, NRZ: 1 = binary 1 (the lower radio frequency), 0 = binary 0 (KR34.20); 0 when not sending |
| uo6 (22) | transmitter key: 1 while a transmission is on the air, otherwise 0 (our rule) |
| ui3 (11) | received data, same polarity. Between transmissions it rests at 0 or at 1; no pulses |

Other output pins are free and not looked at. `uo` pins are 0 at reset; keep data and key 0 until the first transmission.

## Symbols (`.equ`, each may be overridden with `-D`)
- `CLK_HZ, 60000000`; `BPS, 512` (the judge also uses 1200; KR34.21 prefers these two);
- `PREAMBLE, 576`: least number of preamble bits (even; the RTL run uses 32 to save time);
- `PAGER_ID, 1234567`: the pager's 21-bit identity, 0 to 2097151 (never one with the idle codeword's 18 address bits).

## The code
- **Codeword**: 32 bits, bit 1 (the most significant) first (KR34.8). Bits 1-21 information, 22-31 check bits, 32 even
  parity over the whole codeword (KR34.10, 14, 15). Check bits: remainder of (bits 1-21 as x^30..x^10) divided modulo 2
  by x^10+x^9+x^8+x^6+x^5+x^3+1 (x^9 first).
- **Synchronization codeword** SC = `7CD215D8` (KR34.9). **Idle codeword** = `7A89C197` (KR34.13).
- **Address codeword**: bit 1 = 0; bits 2-19 = the 18 most significant bits of the identity; bits 20-21 = function
  (KR34.10). The identity's 3 least significant bits are not sent: they are the number of the frame it is sent in (KR34.4).
- **Message codeword**: bit 1 = 1; bits 2-21 = 20 message bits (KR34.11).
- **Characters**: function 00: 4 bits a character, 5 to a codeword (KR34.16; 0-9 digits, B "U", C space, D hyphen).
  Function 11: 7 bits, International Alphabet No. 5 (KR34.18). Bit No. 1 = the least significant goes first (KR34.16, 19).
  Characters run on over codeword boundaries with no gap. Functions 01 and 10 also use 7 bits here (our rule).
- **Fill** of the last message codeword: function 00 space characters (C, sent 0011); otherwise 0 bits (Null) (KR34.17, 18).
- **Transmission**: preamble 101010... starting with 1 (KR34.2), then batches. A **batch** is the SC and 16 codewords:
  frames 0 to 7 of 2 codewords (KR34.3). Wherever nothing is to be sent, an idle codeword (KR34.6). Always whole batches.

Example (computed by the judge's encoder; the source prints only SC and idle): identity 1234567 (frame 7), function 3,
"Keyer": `4B5A1A25 E9A7384C E9A70305`. Function 0, characters 1 2 D 3 4 5 6: `4B5A0780 C25E14C5 D3199BCD`.

## Encoder: thread 0's inbox
For each page: `N` (number of characters, 0 to 250), identity in 3 bytes (bits 20:16, 15:8, 7:0), function (0 to 3), then N
characters, one a byte (0-15 for function 0, 0-127 otherwise). `FF` in place of N ends the transmission; the next
byte begins the next transmission's first page. The host fills the inbox as fast as it takes bytes (64 clock cycles a
byte), so it never runs dry inside a transmission; there may be more than 16 bytes waiting. No transmission is empty.

Where codewords go (the judge compares every codeword):
1. pages in the order given, each address in the **first** free codeword (either half) of its frame, idles before it;
2. the page's message codewords follow at once, across frames and batches; an SC is never displaced (KR34.5);
3. after a page with message codewords one idle codeword is sent before anything else (KR34.7; an SC does not count).
   After a page with N = 0 the next address may follow at once;
4. after the last page at least one idle, then idles to the end of the batch: if the last page ends in codeword 16, a
   whole further batch of idles follows (KR34.6: the last codeword of a transmission is idle).

Timing of uo5 and uo6 (T = CLK_HZ / BPS cycles, one bit time, not rounded; "slack" is 4 clock cycles):
- every data edge at first rising edge + n T, within slack + 1 in 10^5 of the time since that first edge (KR34.21).
  So the mean rate must be right to 1 in 10^5: at 50 MHz and 1200 bit/s 41667 cycles a bit is right, 41666 is not;
  at 512 bit/s a bit (117187.5 or 97656.25 cycles) needs more than one timer tick. The first edge starts the grid afresh
  in each transmission;
- the preamble has PREAMBLE to PREAMBLE + 64 bits;
- the last bit is a 1; data falls to 0 at its end, on the grid;
- key rises 0 to 2 T before the first data edge and falls 0 to T after the end of the last bit (slack at both ends); data
  is 0 whenever the key is 0;
- the first data edge comes at most 20 T after reset (pages are pushed from reset on), and in later transmissions at
  most 20 T after the key fell. The key is 0 for at least T between transmissions.

## Pager: an outbox (thread 0's or thread 1's, but all bytes in the same one)
Report bytes: `80 + function` a page for PAGER_ID begins; `00`-`7F` a character; `E0` the next codeword of this page is
damaged; `C0` end of page; `C1` page given up.
- **Sync**: search every bit position for the SC. Then take 16 codewords and expect the next SC. If other bits
  are there, report `C1` if a page is open and search again, as before the first SC. The judge never sends 32 bits
  in a wrong place, or a damaged SC, that differ from the SC in 1 or 2 bits. A pager that comes in after the
  preamble syncs on the first SC it hears (KR34.24).
- **Check** every codeword (check bits and parity); any error, even one bit, makes it damaged. Do not correct (our rule).
- **Page begins**: an undamaged address codeword, in either half of the pager's own frame, with its 18 address bits, any
  function. The same bits in another frame are another pager (KR34.4).
- **Page open**: a message codeword gives 20 more bits; report each character once complete (4 bits for function 0,
  else 7). Report fill like characters; drop an incomplete last character. An undamaged address or idle codeword ends the
  page: `C0` (and that address may begin the next page). The SC between batches is not a codeword of the page.
- **Damaged codeword while a page is open**, whatever its first bit: report `E0`, then use its bits 2-21 as received like a
  message codeword's (so the characters stay aligned). If the codeword before it (skipping an SC) was damaged too while the
  page was open: report only `C1` and close the page (KR34.25: two in succession). Ignore what follows until the next page begins.
- Damaged codewords, message codewords and other addresses while no page is open: ignore.
- Each byte is in the outbox at most 16 T after the last bit of the codeword (or wrong SC) it comes from.

What the judge sends: rate BPS within 1 in 10^5, edges rounded to a cycle and otherwise exact; preambles of 576 to 700 bits
(32 on the RTL, none in the late start); the first transmission at least 4 T after reset, any phase, 8 T or more between two. Ours
and close other identities, messages up to 300 characters, damage of 1 to 5 bits or a burst of up to 11 in a codeword.
Encoder and pager work at once, and neither may wait for the other.

## Rules
- File `pocsag.s`; all timing derived from `CLK_HZ` and `BPS`. It must assemble with `keyerasm -D CLK_HZ=60000000`, `=50000000` and
  `=262144`, with any of the symbols overridden. `--check-timing` (no -D; 60 and 50 MHz; also BPS=1200) exits 0 with
  no LATE, UNBOUNDED or LIMIT line, even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed; the host starts thread 0 only. At most 256 words if it fits, up to 512 allowed (tile 0).
- **Wait in blocking instructions** (WAITD, DELAY, WT0/WT1/WTR/WTF, POP, their timeout forms), not in polling loops: the
  simulator skips only time in which both threads wait. On average at most 3000 clock cycles of each bit time may have a
  thread not waiting. Capture, replay and serializer modes 1 and 2 stop the skipping: do not leave them on. Mode 3 is fine.
- Runs: 60 and 50 MHz at both rates, from reset to the longest allowed end of all transmissions plus 20 T (up to 12 batches,
  up to three transmissions a run). The RTL run is at CLK_HZ = 262144, BPS = 512 (512 cycles a bit, 256 instructions a
  thread), PREAMBLE = 32, 161720 cycles; it ends inside the first batch. The host there takes up to 2000 cycles a byte.
