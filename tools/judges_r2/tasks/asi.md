# Task R2-19: `asi`, an AS-Interface slave

Write `asi.s`: Keyer is the digital half of an AS-i slave IC (standard slave, normal address
mode): it hears the master's requests, checks them, answers its own ones and keeps the
slave's few registers. A line transceiver outside the chip makes the levels (sin² voltage
pulses on a DC supply). KR19.n are fact ids.

| Pin | Index | Direction | Signal |
|---|---|---|---|
| ui3 | 11 | in | P: 1 while the receiver sees a positive pulse, idle 0 (KR19.5) |
| ui4 | 12 | in | N: 1 while the receiver sees a negative pulse, idle 0 |
| uio4 | 4 | out | TX: the answer's Manchester-II stream, idle HIGH (KR19.2, KR19.28) |

TX must be 1 from reset on (the pin is an input with a pull-up then) and must never go low
outside an answer: `set` it before `oen`, or use it open-drain. P and N stay 0 while you
send (KR19.27).

**Line code** (KR19.1, .2, .25). A bit is 6 us. The Manchester-II stream idles high; in the
middle of each bit it falls for a 0 and rises for a 1, and between two equal bits it turns
back at the bit boundary. A fall is a pulse on N, a rise a pulse on P. All times count from
the *start* of a pulse. Example, the bits 0 0 1 0 0 1 1 (a whole answer, value 4), us from
the start pulse: `0 N, 3 P, 6 N, 12 P, 18 N, 21 P, 24 N, 30 P, 33 N, 36 P`; as an answer on
TX the same times with N = falls, P = rises.

**Telegrams** (KR19.3, .4), first bit first:
request, 14 bits: `0 CB A4 A3 A2 A1 A0 I4 I3 I2 I1 I0 PB 1`;
answer, 7 bits: `0 I3 I2 I1 I0 PB 1`. PB makes the number of ones between start and end bit,
PB included, even. Example: Broadcast is `0 1 11111 10101 1 1`.

**Checks on a request** (KR19.6 to .12). Any failure makes it invalid:
1. the first pulse after a pause is N; it is the start bit and time 0;
2. two consecutive pulses never have the same polarity;
3. every pulse starts at n * 3 us, -0.875 to +1.5 us, n = 1 to 26;
4. there is a pulse in the middle of every bit: n * 6 us, n = 1 to 13;
5. parity is even; 6. the pulse at 78 us (the end bit) is P;
7. length: no pulse in the first bit time after the end pulse if you are synchronised, in
   the first three if you are not.

Invalid (KR19.13): no answer, no byte to the host, no register changes. You are then *not
synchronised*, wait for a pause (no pulse for a while), and are ready for the next request.
A right request, to any address, makes you *synchronised*. After reset the state is yours to
choose, it is not tested. Activity on P or N shorter than 0.75 us is no pulse: ignore it
everywhere.

**What the judge's line really does** (you need no more than this):
- pulses last 1.0 to 1.8 us (unverified, KR19.31), right ones start -0.7 to +1.3 us round
  their place, each 2.2 us or more after the one before, and P and N never overlap; a pulse
  meant to be mistimed starts 1.81 us late;
- spikes last 0.1 to 0.6 us, on either pin, 0.5 us or more clear of everything else, inside
  requests and between telegrams;
- rule 7: a forbidden pulse starts at most 6.1 us after the end pulse (any state) or at 12
  or 18 us (not synchronised, right after another invalid request). When you are
  synchronised by the request just before, one N pulse 11.7 to 12.3 us after the end pulse
  is allowed: answer as usual;
- in a right telegram pulses are at most 8.0 us apart; the next request starts 15 us or more
  after the end pulse (last edge) of an answer, yours or another slave's (KR19.15), 75 us or
  more after that of a request nobody answers;
- other slaves answer requests to their addresses (7 bits, on P and N, 24 to 66 us after the
  end pulse). Ignore those answers; what they do to your synchronised state is not tested.
- invalid requests: wrong parity, a P pulse 3 us before the start pulse, all polarities
  swapped, a 1 as start bit, one boundary pulse missing or added, a bit without its pulses,
  a mistimed pulse, end bit 0, cut short, too long.

**Your answer** (KR19.14, .8). The first fall of TX comes 18 to 66 us after the start of the
request's end pulse (2 to 10 bit times of pause). Every other edge of TX is within 0.25 us
of n * 3 us after that first fall. (The source allows -0.875 to +1.5 us at the receiver; the
0.25 us is this sheet's own share for the chip.) TX then stays high.

**Calls** (KR19.16 to .24). Only requests whose A4..A0 is your address count, except
Broadcast. `-` = any value.

| Request | CB | address | I4..I0 | answer | effect | byte to host |
|---|---|---|---|---|---|---|
| Data_Exchange | 0 | own, not 0 | 0 dddd | input nibble | see below | 0x00 + d |
| Write_Parameter | 0 | own, not 0 | 1 pppp | pppp | enables data | 0x10 + p |
| Address_Assignment | 0 | 0, own is 0 | aaaaa | 0110 | address = a, stored | 0x20 + a |
| Delete_Address | 1 | own, not 0 | 00000 | 0000 | address = 0, not stored; data disabled; S0 = 1 | 0x40 |
| Write_ID_Code_1 | 1 | 0, own is 0 | 0 cccc | 0000 | ID1 = c | 0x60 + c |
| Read IO / ID / ID1 / ID2 | 1 | own | 10000 / 10001 / 10010 / 10011 | the nibble | - | none |
| Read_Status | 1 | own | 11110 | 0 0 0 S0 | - | none |
| Reset_Slave | 1 | own | 11100 | 0110, then reset | reset | 0x50 |
| Broadcast (Reset) | 1 | 11111 | 10101 | none | reset | 0x50 |

- *reset*: address = the stored one, data disabled, S0 = 0; ID1 and the input nibbles stay.
  The next request starts 2 ms or more later (KR19.26).
- Data_Exchange while data is disabled (after start, reset, Delete_Address, until a
  Write_Parameter): no answer, no byte.
- No answer, no byte, no effect: with CB = 1, own address not 0: 00001 to 00111, 01001 to
  01111, 10111, 11101, 11111; address 0: 10100, 10110, 10111, 11000 to 11011, 11101, 11111
  (KR19.20). The judge sends no other undefined code, does not read the status between a
  store and the next reset, and assigns only addresses 1 to 31. A store takes effect at
  once.

**Host** (thread 0's inbox and outbox). Inbox, once, first: byte 0 the stored address (0 to
31), byte 1 = IO code * 16 + ID code, byte 2 = ID1 * 16 + ID2. Each further byte is an input
nibble (low 4 bits; ignore the high ones): every Data_Exchange you answer takes the next
one; if the inbox is empty it uses the last one again. Bytes arrive every 64 cycles while
there is room; the three configuration bytes are there within 1000 cycles, the first request
starts 60 us or more after reset. Outbox of thread 0: one byte per accepted call as in the
table, in order; nothing else. It is read at the end, 90 us or more after the last request.

**Runs.** Up to 15 ms and 61 requests each, at 60 and at 50 MHz; the RTL run is 1.6 ms at 60
MHz, 7 inbox bytes, its host up to 2000 cycles late per outbox byte.

**Rules.** The file is `asi.s`. `.equ CLK_HZ, 60000000`, all timing from `CLK_HZ`; assembles
with `keyerasm -D CLK_HZ=60000000` and `=50000000`; `--check-timing` (no other -D, both
clocks) exits 0 with no LATE, UNBOUNDED or LIMIT line, not even a waived one (waived WAITS
are allowed). One tile, both threads allowed, the host starts thread 0; 256 words if it
fits, at most 512 (tile 0 only).
