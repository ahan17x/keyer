# Serializer mode 3: the SPI master (programmer guide)

A page of the chip's manual for firmware writers (F-013 in
`docs/FACTORY_LOG.md`; it joins `isa.md`, `SERIALIZER.md` and `CAPTURE.md`
in a writer's sandbox). It is written from `docs/SEMANTICS.md` section
15.8 (version 0.11); where the two differ, SEMANTICS wins.

## 1. What it is, and where

Mode 3 turns the serializer (`SERIALIZER.md`) into an SPI master. Each
byte firmware queues goes out on MOSI, one bit per SCK clock, and at the
same time one byte comes in from MISO. The engine makes SCK and MOSI; it
has **no chip select**: CS_n is an ordinary pin that firmware drives.
There is no CRC, no bit stuffing, no frame end and no receiver clock
recovery in this mode.

Mode 3 exists only in a 512-word tile (tile 0 of the three-tile chip, from
hardware tag `keyer-s3`). The simulator `keyersim.Machine` is such a tile.
A 256-word tile treats mode 3 as off.

## 2. Configuration (`SERCFG`)

One byte, as in `SERIALIZER.md` section 3, with bits 2, 3 and 5 read
differently in mode 3:

| Bits | Name | Mode 3 meaning |
|---|---|---|
| 1:0 | mode | 3 |
| 2 | cpol | SCK's idle level |
| 3 | cpha | 0: the first SCK edge of a bit (the leading edge) is the sampling edge; 1: the second (the trailing edge) is |
| 4 | rxen | 1: received bytes are kept for `SERRX`; 0: they are dropped |
| 5 | msb | 1: most significant bit first (out and in); 0: least significant first |
| 7:6 | k | the pin set below |

SPI's usual mode numbers map as: SPI mode 0 = cpol 0, cpha 0; mode 1 =
cpol 0, cpha 1; mode 2 = cpol 1, cpha 0; mode 3 = cpol 1, cpha 1 (this
page's "mode 3" is the serializer's mode, not SPI mode 3).

Example: SPI mode 0, MSB first, receive on, pin set k = 2:
`2 << 6 | 1 << 5 | 1 << 4 | 3` = `0xB3`.

**Pins** for pin set k:

| k | SCK | MOSI | MISO (input) |
|---|---|---|---|
| 0 | uio0 (pin 0) | uio1 (pin 1) | ui3 (pin 11) |
| 1 | uio2 (pin 2) | uio3 (pin 3) | ui4 (pin 12) |
| 2 | uio4 (pin 4) | uio5 (pin 5) | ui5 (pin 13) |
| 3 | uio6 (pin 6) | uio7 (pin 7) | ui6 (pin 14) |

Each edge the engine writes on SCK or MOSI also enables that pin's
output (push-pull). A pin in open-drain mode ignores the engine
(`SERIALIZER.md` section 3), so leave both pins push-pull. CS_n is any other output pin, written by firmware.

## 3. Speed: the owner's timer

The thread that executes `SERCFG` is the owner; its timer period (`SETT`)
is T. Every T cycles there is a *symbol tick*, and each tick writes one
SCK edge, so:

- an SCK half period is T cycles: **SCK = clock / (2 T)**. At 60 MHz,
  T = 1 gives 30 MHz, T = 2 gives 15 MHz, T = 3 gives 10 MHz; at 50 MHz,
  T = 1 gives 25 MHz;
- a byte takes 16 ticks (16 T cycles);
- the timer also paces the owner's `WAITD`. Change `SETT` only between
  frames (after `SERWT`), never while a byte is moving.

**MISO's time.** A received bit is taken from MISO about 2 T - 1 cycles
after the slave's own shift edge reaches it, less the slave's
clock-to-output time and the pad round trip (about 10 ns, an estimate). At
T = 1 that leaves under one cycle: only a very fast slave. **T >= 2 leaves
at least three cycles** and is the safe choice when bytes are read back.
The input pins have a two-cycle synchroniser (`isa.md`), which this
already counts.

## 4. A transfer, step by step

1. Before the first frame: `SETT T`; drive CS_n inactive; set SCK to its
   idle level `cpol` and enable SCK and MOSI as outputs with ordinary pin
   instructions (as `isa.md`'s `clr`/`set` and `oen`), because the engine
   writes SCK only from the first bit's leading edge on (and MOSI, with
   cpha = 1, from there too); then `SERCFG` with mode 3.
2. Drive CS_n active (an ordinary pin write), and wait the slave's CS
   setup time if it has one.
3. Queue the bytes with `SERTX rs` (or `SERI n`): each blocks only while
   the holding register is full. With cpha = 0 the first bit appears on
   MOSI at the tick that starts the frame, one half period before the
   first SCK edge.
4. With rxen = 1, take one byte with `SERRX rd` for every byte sent: it
   returns the byte received during that byte's eight clocks, Z = 0. There
   is no frame end in mode 3, so `SERRX` never returns Z = 1, and a
   `SERRX` with no byte coming blocks: count the bytes, or use the timed
   form `SERRXT` with a deadline.
5. `SERWT` waits until the last byte's last clock is done; SCK is then at
   `cpol`. Then drive CS_n inactive.

**Back to back.** Bytes go out with no gap between them when the next
`SERTX` completes before the current byte's last trailing edge; the
blocking `SERTX` paces a loop by itself. If firmware is later than that,
the frame simply pauses with SCK idle and resumes with the next byte (no
CS_n change), which an SPI slave accepts.

**Reading while writing.** The engine keeps one received byte. If a second
byte completes before `SERRX` took the first, the second is lost and
status bit 7 (overrun) is set. A loop that sends and reads must
therefore read each byte before the next one finishes: at T = 2 that is
within 32 cycles (16 slots of one thread). A write-only transfer should
set rxen = 0, so nothing piles up.

Received bits are counted from `SERCFG` on, eight to a byte, one per bit
sent, so the bytes stay aligned across frames; only `SERCFG` restarts the
count.

## 5. Status, and stopping a frame

`SERST` (as `SERIALIZER.md` section 3): bit 1 transmitter busy, bit 2 a
received byte is waiting, bit 7 overrun. The other bits stay 0 in mode 3.

A `SERCFG` while a frame is moving aborts it: SCK returns to the `cpol`
of the configuration being replaced, at once; MOSI is left as it was.
Every frame that ends normally also ends with SCK at `cpol`.

## 6. Checklist

- SCK = clock / (2 T); T from the owning thread's `SETT`.
- SCK idle level set by firmware before the first frame; CS_n by firmware
  around each transfer; raise CS_n only after `SERWT`.
- One `SERRX` per byte sent when rxen = 1; rxen = 0 when nothing is read.
- T >= 2 when the slave's answer on MISO matters.
- Tile 0 (512 words) only.
