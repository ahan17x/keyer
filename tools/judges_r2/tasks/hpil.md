# hpil: an HP-IL loop device (talker, listener, service request)
HP-IL (Hewlett-Packard Interface Loop) joins instruments in a ring. Frames travel one way, from each
device's output to the next one's input (KR20.1). Keyer is **one device**; the judge plays all the
rest: controller, other devices, cable. Every frame reaches you on the input; you repeat it, change
it, replace it or absorb it. Facts carry ids (KR20.n) of the November 1982 specification.
Your subset, in its terms (KR20.50): T1,2,3,4 L1 SR1 AA1 PD0; C0 RL0 PP0 DC0 DT0 DD0.
## Pins and line
The line has three levels. Two logic signals each way stand for them; a transceiver and transformer
outside the chip make the voltages. Both signals 0 = idle. Never both 1.
- in: `ui3` (pin 11) = line high, `ui4` (pin 12) = line low. Out: `uo5` (21) = high, `uo6` (22) = low.
- uio0-7 (pull-ups outside), uo2-4 and uo7 are free for your own use; the judge does not look at them.

**Bits** (KR20.4 to .6). One = a high pulse, then a low pulse. Zero = low, then high. Each pulse (a
"half") nominally 1 us, then idle, nominally 2 us. The first bit of a frame, the **sync bit**, has its
pair twice: one = high low high low, zero = low high low high, then idle.
**Frame** (KR20.3): 11 bits, C2 (the sync bit) C1 C0 D7 D6 ... D0. Nominal length 46 us (KR20.7).
Example, SDA = 101 01100000, one character per us: `+-+-00 -+00 +-00 -+00 +-00 +-00 -+00 -+00 -+00
-+00 -+00`.

**Your output must keep** (KR20.10 to .16), measured on the pads, no tolerance beyond the figures:
- a half: 950 to 1500 ns, from its rise to the rise of the next half, for the last half of a bit to
  its fall; and within 10 % of the mean half of its frame;
- both signals 0 between two halves of one bit for 0 to 120 ns, never both 1;
- idle between two bits of a frame 1.9 to 10 us; between two frames at least 5 us;
- no pulses but whole frames.
**Reply time** (the task's limit, from the usual 3 to 5 kbyte/s, KR20.8): your frame *ends* at most
100 us after the end of the frame it answers, or of your frame before it if that is later. You may take
in the whole frame before you repeat it (KR20.25), or start sooner.

**The input you get**: halves of 950 to 1500 ns from rise to rise, the signal itself falling up to
200 ns early (so at least 750 ns high) except in the last half; idle between bits 1.9 to 10 us in
ready frames, 1.9 to 8 us in all others; speeds change from frame to frame.
In about every seventh bit (some runs: every second), never in a sync, an **extra pulse** of 200 to
1000 ns follows the bit at once: high low high is still a one, low high low a zero (KR20.17); at least
1.9 us of idle follow it. Up to 14 bits with no sync before them can come before a frame, as if you
had missed its start: ignore them (KR20.18).
**Overlap**: at least 5 us of idle lie between two incoming frames, but you must **receive while you
send** (KR20.28, .29):
- your own data frame can start to come back 4 us after its first edge;
- an IDY or IFC can come while you are sending a data frame; repeat it after your frame ends. After an
  IDY your data frame comes back 5 us later at the earliest, perhaps before you have ended the frame
  you are sending. Nothing further comes until both are answered;
- otherwise the next frame comes 1.5 us or more after the end of your reply.

## Frames (KR20.19 to .22)
| C2 C1 C0 | class | | D7..D0 |
|---|---|---|---|
| 0 E S | data (DOE) | E = 1: end byte; S = 1: service request (SRQ) | the byte |
| 1 0 0 | command (CMD) | IFC 10010000, AAU 10011010, UNL 00111111, UNT 01011111 | LAD a 001aaaaa, TAD a 010aaaaa |
| 1 0 1 | ready (RDY) | RFC 00000000, ETO 01000000, ETE 01000001, NRD 01000010, TCT 01100100 | SDA 01100000, SST 01100001, SDI 01100010, SAI 01100011, AAD n 100nnnnn |
| 1 1 S | identify (IDY) | S = 1: service request | any |

## What you do with each incoming frame
State at start: no assigned address, own address 8 (default), not talker, not listener.
1. **Commands**: always repeated unchanged, then obeyed. IFC: not talker, not listener; a transmission
   in progress is dropped, nothing more of it is sent, its last data frame does not come back; address
   and service request stay (KR20.37, .38). AAU: no assigned address, own address 8 again; talker or
   listener stays so (KR20.45, .46). LAD own address: listener, no longer talker. UNL (LAD 31): not
   listener. LAD of others: no change. TAD own address: talker, no longer listener. TAD of others and
   UNT (TAD 31): not talker (KR20.35, .36). All other commands, defined or not: repeated only.
2. **AAD n**, n 0 to 30, while you have no assigned address: n becomes your own and assigned address,
   and you send AAD n+1 instead (30 gives 31). AAD 31, and any AAD once assigned: repeated (KR20.43, .44).
3. **SDA, SST, SDI, SAI while talker**: not repeated; you send your first data frame in its place, and
   you are "sourcing" until your ETO or ETE. SDA: the host's data; with none waiting, ETO at once
   (KR20.31). SST: one byte, the status. SDI: the 8 bytes `KY130A` CR LF (KR20.47). SAI: 0x4E (KR20.48).
   E is 0 in these three. SST, SDI and SAI start at their first byte every time (KR20.34).
4. **Data frame while sourcing**: it is your last one coming back; absorb it. Compare E and the byte (not
   S) with what you sent. Different: send ETE, the transmission is over (KR20.32). Same: send your next
   data frame, or ETO if there is none (KR20.30). After ETO or ETE you are still talker.
5. **NRD while sourcing**: repeat it. Your last data frame comes back after it; check it as in 4 and send
   ETO (or ETE) even if more is waiting. The next SDA goes on with the next byte (KR20.33).
6. **Data frame while listener**: to the host (below), and repeated.
7. Everything else (data for others, IDY, TCT also while talker, RFC, ETO, ETE, NRD, SDA etc. while not
   talker, undefined codes): repeated unchanged except for S (KR20.23, .49).

**Service request, S.** Bit 6 of the status byte is "rsv". A request begins when rsv goes from 0 to 1 and
ends when rsv goes to 0 or when you are asked for status (SST): the status frame itself already has S = 0,
and no new request begins until rsv has been 0 (KR20.39, .40). While it lasts, S = 1 in every data and IDY
frame you send or repeat. Never clear an S that comes in on a frame you repeat.
While you source data without a request of your own, pass on others': if your last frame came back with
S = 1, your next has S = 1; the first one after such a return may still have 0, a second in a row may not;
if it came back with S = 0, the next has 0 (KR20.41). Each transmission starts afresh: S of its first
frame is your own request alone.
## Host
**Inbox of thread 0**: records of two bytes, kind then value. Kind 0: data byte; 1: end byte (E = 1);
2: status byte (0x00 at reset, KR20.42). Records are used in order. A data record is used up when its
frame is sent, also if it comes back changed. A status record comes only when no data record is waiting, and
the next frame begins at least 100 us after it: by then it must be in force (data records may follow
it directly). Messages are 1 to 45 records; the host keeps the inbox filled (a byte every 64 cycles while
there is room), so "none waiting" means the inbox is empty.
**Outbox of thread 0**: for each data frame heard as listener two bytes: C2 C1 C0 as it came in (0 to 3),
then the byte. Nothing else, ever. The outbox of thread 1 stays unused.
## Example (KR20.54), frame in > frame out, records 0 0x41, 0 0x42 waiting
IFC > IFC, RFC > RFC, AAD1 > AAD2, TAD1 > TAD1, RFC > RFC, SDA > DAB 0x41, DAB 0x41 > DAB 0x42,
DAB 0x42 > ETO, UNT > UNT, RFC > RFC, LAD1 > LAD1, RFC > RFC, END(S) 0x0A > END(S) 0x0A and outbox 03 0A.
## Rules
- The file is `hpil.s`; `.equ CLK_HZ, 60000000`, all timing derived from `CLK_HZ`; it assembles with
  `keyerasm -D CLK_HZ=60000000` and `=50000000`; `--check-timing` (no -D, 60 and 50 MHz) exits 0 with no
  LATE, UNBOUNDED or LIMIT line, even a waived one (waived WAITS lines are allowed).
- One tile, both threads allowed, thread 0 started by the host. At most 256 words if it fits (then it
  runs on any tile), up to 512 allowed (tile 0 only).
- A run lasts up to 40 ms (80 ms at most). It is recorded from reset, when `uo` pins are 0 and `uio` pins
  are inputs with pull-ups. The input is idle for the first 100 us; be ready then. The output stays idle
  until the first frame has come.
## What the judge does
At 60 and 50 MHz it runs sessions of about 100 frames with random bytes, lengths, addresses and speeds:
listening; talking (NRD, IDY, others' SRQ); status, identities, service requests; frames that only pass;
data that comes back changed; IFC in mid transmission. It decodes your output from the recorded edges and
wants exactly the frames above, in order and nothing else, the right outbox bytes, and every limit above.
On the RTL it runs one session of 13 frames with all records in the inbox from the start.
