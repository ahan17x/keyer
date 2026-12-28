# R2-18 `rds`: an RDS baseband codec

Write `rds.s`: the chip is the data end of both an RDS encoder (TX) and an RDS
receiver (RX), **at the same time and independently**, at the standard's only
rate. Facts are from NRSC-4 (April 1998); `KR18.x` are their ids. Limits marked
(J) are this sheet's, where the standard gives none.

## Pins and line
TX is uo5 (pin 21), to a shaping filter and 57 kHz modulator outside the chip
(KR18.22). RX is ui3 (pin 11), from a demodulator and slicer outside the chip.
Both are plain logic: 1 stands for a positive, 0 for a negative signal.

- **Rate** 1187.5 bit/s +-0.125 bit/s (KR18.1). A half bit is `CLK_HZ / 2375`
  cycles: 25263.2 at 60 MHz, 21052.6 at 50 MHz, 600 at 1.425 MHz.
- **Differential coding** (KR18.3): encoded bit = previous encoded bit XOR data
  bit; for TX the encoded bit before the first is 0 (J). RX: data bit = encoded
  bit XOR the previous one, right **whichever way up the RX line is**.
- **Biphase symbol** (KR18.4): encoded 1 = high for half a bit, then low for
  half a bit; encoded 0 = low, then high. Every symbol has an edge in its
  middle, and one between two symbols only when they are equal. So a level held
  for a whole bit runs from one symbol's middle to the next's, and occurs
  exactly at a data 1: that tells middles from boundaries.

## Blocks and groups (both directions)
- A group is 4 blocks, a block 26 bits: a 16-bit information word, then a
  10-bit checkword, each most significant bit first (KR18.5, KR18.6).
- checkword = (information word * x^10 mod g(x)) XOR offset word, with
  g(x) = x^10 + x^8 + x^7 + x^5 + x^4 + x^3 + 1 (0x5B9) (KR18.8, KR18.9).
- Offset words (KR18.10), and the remainder mod g(x) of (the received 26-bit
  word as a polynomial * x^10), which is constant for a right block (KR18.14):

| Block | Offset | Binary | Remainder of word * x^10 |
|---|---|---|---|
| 1 | A | 0011111100 = 0x0FC | 0101111111 |
| 2 | B | 0110011000 = 0x198 | 0000001110 |
| 3, version A | C | 0101101000 = 0x168 | 0100101111 |
| 3, version B | C' | 1101010000 = 0x350 | 1011101100 |
| 4 | D | 0110110100 = 0x1B4 | 1010010111 |

  (Without the x^10 the remainder of a right block is its offset word.)
- Version (KR18.7): B0 is bit 11 of block 2's information word. 0: version A,
  block 3 has offset C. 1: version B, offset C' (block 3 then repeats block 1's
  word; the host already sends it so).
- Examples (KR18.13): word 0x0001: checkword 0110111001 before the offset, with
  offset B 0000100001. Word 0xFFFF: 0011001101, with B 0101010101.

## TX
- The host puts whole groups in **thread 0's inbox**: 8 bytes each, block 1 to
  4, high byte first, from reset on, one byte every 64 cycles while there is
  room: the next group is there before it is needed.
- The first bit on the line is the first bit of the first group's block 1. It
  starts at most 10 bit periods after reset (J). TX is low until then, with no
  other edge: a first encoded 0 shows its first edge in its middle.
- No gap between blocks or groups (KR18.6). After the last group the line is
  free: hold, go low, or repeat; it is not looked at.
- Rate, measured from first to last edge: within the limit above. Every edge
  within +-8.77 us (half a 57 kHz cycle, KR18.2) of one even grid (J).

## RX
The judge's stream starts about one bit period after reset or later (the pin is
low before), anywhere in a block (KR18.23): 12 to 25 bits, with a data 1 among
the first four, come before the first whole block. It then runs without a pause
to the end of the run, at any rate within the limit above, each edge up to
8.77 us off its place, in either polarity.

1. **Finding sync** (KR18.15, KR18.17): test the last 26 bits at every bit. Two
   valid offsets in group order (A, B, C or C', D, A, ...) n x 26 bits apart,
   any n from 1 to 6, are sync (one run has only every third block right). A
   single valid offset may be an accident and must not stop the search for good.
   Test only once 26 bits have come in with a known bit clock. The judge's
   streams have no accidental *pair*.
2. **In sync**, report every block, beginning with the one that completed the
   pair (or a later right one), then all that follow, none left out. Block 3 is
   right with offset C or C', without regard to B0.
3. **Wrong blocks** (any other syndrome) are reported as wrong and never
   corrected; their place in the group still counts on. Sync is kept through
   10 wrong blocks in a row (J) and given up after at most 50 in a row
   (KR18.16; 43 wrong of the last 45, KR18.18, fits). Then search as in 1.
4. **Limits**: the first record is for whole block 46 or earlier, counted from
   the start of the stream or from sync being given up (1 s, KR18.17). In a
   stream with no accident before it (all runs at 60 and 50 MHz) it is for the
   second or third whole block. A record is complete in the outbox at most 4
   bit periods after its block's last bit ends (J).

Records go to **one** thread's outbox (either; the other stays empty), and no
other byte, and none while there is no sync or no signal:

- right block: 3 bytes, status, information word high byte, low byte. Status is
  0x00 for A, 0x01 for B, 0x02 for C, **0x04 for C'**, 0x03 for D;
- wrong block: 1 byte, 0x80, 0x81, 0x82, 0x83 for place 1, 2, 3, 4 in the group.

Damage the judge does: symbols inverted (each makes two wrong data bits, perhaps
in two blocks), bursts of up to 24 symbols, the line turning over in mid-stream
(one wrong data bit), 10 wrong blocks in a row, and bits lost or added (1 or 11,
at a symbol boundary: the bit clock never jumps), after which every block is
wrong until sync is found anew.

## Runs and rules
- Clocks: 60 and 50 MHz (about 126 bit periods a run), and **1.425 MHz** for the
  long runs (up to 3000 bits) and the RTL run: 1200 cycles, so 600 slots a
  thread, per bit. Both directions run at once, except that some runs have a
  silent (low) RX.
- The file is `rds.s`, with `.equ CLK_HZ, 60000000` and all timing derived from
  `CLK_HZ`. It must assemble with `-D CLK_HZ=60000000`, `=50000000` and
  `=1425000`. `keyerasm --check-timing` at 60 and 50 MHz exits 0 with no LATE,
  UNBOUNDED or LIMIT line, not even a waived one (waived WAITS lines are fine).
- One tile; the host starts thread 0, both threads may be used. At most 256
  words if it fits (any tile), else up to 512 (tile 0).
- The judge decodes TX from its edges alone and compares every bit with what the
  host sent, and compares the outbox with the stream it played.
