# How much clock offset and jitter the receivers take

The serializer receives two line codes: Manchester (10BASE-T, on tile 0)
and NRZI (low-speed USB, on all three tiles). Neither has a clock wire, so
each receiver has to follow the transmitter's clock from the line's own
edges. This page gives how far the transmitter's bit rate can be off, and
how far its edges can move, before a frame is lost, measured on the chip's
own RTL as it is frozen, and sets each figure next to what the standard
asks.

The measurement and its harness come from an independent design review of
the frozen chip (2026-12-23), made in a separate session. They are in this
repository as a test, so that every figure below is reproduced on every change to
`src/`:

```sh
python3 -m pytest tools/test_rx_tolerance.py -q     # about 20 s on an 8-core Mac; needs Verilator 5
```

The workflow `.github/workflows/rx_tolerance.yaml` runs the same file on
GitHub.

## How it is measured

`test/rx_tolerance/rxsim.cpp` models the line in continuous time: a
transmitter with its own bit clock, offset from the chip's by a set number
of parts per million (ppm), starting each frame at a random phase, with
each edge moved by a chosen jitter. The chip's 60 MHz clock samples that
line once a cycle and the samples drive the pads of
`test/rx_tolerance/rx_dut.v`, which holds the chip's real input
synchroniser (`keyer_pins`) and serializer (`keyer_ser`) from `src/`, and
nothing else. For tiles 1 and 2 the same wrapper holds `keyer_s0_pins` and
`keyer_s0_ser`.

A frame passes when the bytes a receive loop reads equal the bytes sent,
exactly one end of frame is reported, the CRC verdict is good and no error
flag is set. 10BASE-T frames are 64 or 1518 bytes of random data with
their FCS; USB packets are 8-byte DATA packets (random, or all 0xFF, which
gives the most stuffed bits), tokens and handshakes.

Each figure is a pair: the last value at which no frame failed and the
next value on the review's grid, at which at least one did. The test runs
only those two points for each row, with the review's frame counts and
seed (20261223). Run on 2026-12-23 (macOS, Verilator 5.052, Icarus 13): 98 rows (66 on tile 0,
and the 32 USB rows again on tiles 1 and 2), every one with the review's
boundary, and at every first-failing point the same number of failed
frames as the review's tables for tile 0. The harness here is the
review's, not a near copy.

To run one point by hand:

```sh
OUT=/tmp/rxtol; sh test/rx_tolerance/build.sh $OUT
$OUT/rxsim_frozen --mode eth --len 64 --frames 2000 --seed 20261223 --ppm 200000    # frames=2000 fail=0
$OUT/rxsim_frozen --mode eth --len 64 --frames 2000 --seed 20261223 --ppm 205000    # frames=2000 fail=2000
```

The jitter models (`rxsim.cpp` header): `--bin A` moves each edge A early
or A late at random; `--dcd D` moves rising edges D/2 late and falling
edges D/2 early (duty-cycle distortion); `--uni A` moves each edge by a
random amount in +-A; `--gauss S` by a Gaussian of standard deviation S;
`--alt A` moves edges alternately A late and A early, so the time from one
edge to the next is off by 2A; `--pair A` moves them in pairs (+A, +A, -A,
-A), so the time to the transition after next is off by 2A.

## 10BASE-T receive (tile 0)

The chip at 60 MHz takes 3 cycles per half bit.

| Condition | Frames per point | No frame failed at | Frames failed at the next point | Command (last passing point) |
|---|---|---|---|---|
| Transmitter fast, 64 B and 1518 B frames | 2000; 100 | +200,000 ppm | +205,000: all | `rxsim_frozen --mode eth --len 64 --frames 2000 --seed 20261223 --ppm 200000` |
| Transmitter slow, 64 B and 1518 B | 2000; 100 | -250,000 ppm | -255,000: all | `... --ppm -250000` |
| Each edge A early or late at random, at 0 and +-200 ppm, 64 B and 1518 B | 1000; 60 | A = 8.0 ns | 8.5 ns: 1 to 670 | `rxsim_frozen --mode eth --len 64 --ppm 200 --frames 1000 --seed 20261223 --bin 8` |
| Duty-cycle distortion, either sign, at 0 and +-200 ppm | 1000; 60 | 16.5 ns | 17.0 ns: 1 to 664 | `... --dcd 16.5` (and `--dcd -16.5`) |
| Each edge uniform in +-A, at 0 and +-200 ppm | 1000; 60 | 8.0 to 8.5 ns (by row) | 8.5 to 9.0 ns | `... --uni 8.5` |
| Gaussian edges, standard deviation S, at 0 and +-200 ppm | 1000; 60 | 2.0 to 3.0 ns (by row) | 2.5 to 3.5 ns | `... --gauss 2.5` |

All four jitter models say one thing: the time from one edge to the next
may be off by up to 16.5 ns, about one 16.67 ns clock cycle, and no more.
Two edges each moved 8.5 ns the opposite way are 17 ns off.

How fast it gets worse beyond the boundary (2026-12-26, 0 ppm, seed 777,
the same `rxsim_frozen`; frames lost):

| Each edge moved by | 64 B, 20,000 frames: A early or late | 64 B: uniform in +-A | 1518 B, 1,000 frames: A early or late | 1518 B: uniform |
|---|---|---|---|---|
| 8 ns | 0 | 0 | 0 | 0 |
| 8.5 ns | 404 | 19 | 22 | 13 |
| 9 ns | 1,602 | 762 | 85 | 85 |
| 10 ns | 4,029 | 3,590 | not run | not run |
| 13.5 ns | 12,439 | 12,230 | not run | not run |

So the limit on each edge is 8 ns. A test with a few frames a point reads
it too high: at 8.5 ns 98 % of short frames still arrive.

**What the standard asks.** Both 10BASE-T figures below come from IEEE
802.3, which could not be fetched (FACTS E1, E15): they are **unverified**.

- Offset: the bit rate is 10 Mbit/s within 0.01 % (100 ppm) (E1,
  **unverified, from memory**), plus the chip's own clock (the demo board
  measured +92 ppm, FACTS C15). The receiver takes 200,000 ppm fast and
  250,000 ppm slow, about 1,000 times that, for 64- and 1518-byte frames
  alike: it re-times on every mid-bit edge, so an offset never adds up over a frame.
  10BASE-T receive does not need an accurate clock on the chip.
- Jitter: a station must accept packets with 13.5 ns of jitter (802.3
  14.3.1.3.1, not fetched; FACTS E15 quotes it from the UNH-IOL test suite,
  a secondary source, **unverified**). If 13.5 ns is on the time between
  two edges, the receiver meets it with 3 ns left for the external
  comparator. The UNH-IOL suite reads it per edge instead: crossings 73 to
  127 ns apart where 100 ns is nominal, 27 ns either way. On that reading
  **the receiver does not meet it**: it loses frames once two edges are 17
  ns off. The limit is the 3 samples per half bit at 60 MHz, not missing
  clock recovery; the review sized a filtered-phase receiver and found it
  does not close this either (and the chip is frozen).

## Low-speed USB receive (tiles 0, 1 and 2)

The chip at 60 MHz takes 40 cycles per bit.

| Condition | Frames per point | No frame failed at | Frames failed at the next point | Command (last passing point) |
|---|---|---|---|---|
| 8-byte DATA of 0xFF (most stuffing), transmitter fast / slow | 2000 | +68,000 / -69,000 ppm | +69,000: 1518; -70,000: 1755 | `rxsim_frozen --mode usb --kind data --len 8 --ones --frames 2000 --seed 20261223 --ppm 68000` |
| 8-byte DATA, random bytes | 2000 | +68,000 / -69,000 ppm | 81; 89 | `... --kind data --len 8 --ppm 68000` |
| Token | 2000 | +68,000 / -69,000 ppm | 19; 23 | `... --kind token --ppm 68000` |
| Handshake | 2000 | +98,000 / -95,000 ppm | 10; 163 | `... --kind hs --ppm 98000` |
| DATA of 0xFF, edges alternately A late and A early, transmitter at 0 / +15,200 / -15,200 ppm | 1000 | A = 150 / 110 / 130 ns | 160 / 120 / 140 ns: 1000; 1000; 535 | `rxsim_frozen --mode usb --kind data --len 8 --ones --ppm 15200 --frames 1000 --seed 20261223 --alt 110` |
| The same, edges moved in pairs | 1000 | A = 150 / 110 / 130 ns | 160 / 120 / 140 ns | `... --pair 110` |
| Tokens, edges alternately late and early | 1000 | A = 150 / 110 / 130 ns | 160 / 120 / 140 ns | `rxsim_frozen --mode usb --kind token --ppm 15200 --frames 1000 --seed 20261223 --alt 110` |

The test also has the review's other USB jitter rows: edges uniform in
+-A and edges A early or late at random, for DATA and tokens, and tokens
with edges moved in pairs (15 more rows). Tiles 1 and 2's receiver gives every USB
row above exactly the same figures, down to the number of failed frames
(`rxsim_s0`, the same 32 rows).

So the receiver takes edges from one to the next off by 2A = 300 ns with
the transmitter on frequency, 220 ns with it 15,200 ppm fast and 260 ns
with it 15,200 ppm slow (the offset on top).

**What the standard asks** (USB 2.0, fetched 2026-12-23; FACTS U1, U25,
U26):

- Offset: a low-speed device transmits within 1.5 % (15,000 ppm, U1); a
  host within 0.05 % (500 ppm, U25). The receiver takes 68,000 ppm, about
  4.5 times the device figure, so it receives a host's packets as a device
  and a device's packets as a host, with room for its own clock.
- Jitter (Table 7-10, measured on the time between transitions, U26): a
  device's port must receive with 75 ns to the next transition and 45 ns
  for paired transitions; a host's port with 152 ns and 200 ns. The
  receiver takes 300 ns on frequency, and 220 ns with the transmitter
  15,200 ppm fast, more than the host figures with the frequency error on
  top.

## Cross-check with Icarus

The result does not rest on Verilator alone. For 11 cases (8 on tile 0,
both line codes, with and without jitter and offset, one of them a
failing offset; 3 on tiles 1 and 2) `rxsim --dump` writes the pad levels
of every cycle, `test/rx_tolerance/replay_tb.v` replays them in Icarus
into the same wrapper, and the bytes and ends of frame Icarus logs must
equal Verilator's, cycle for cycle (`test_icarus_replay_equals_verilator`).

## What this does not cover

- The line is a clean logic level at the pin: no comparator, no
  metastability (a sample at an edge resolves to one side or the other,
  as the model does), no D+/D- skew, no noise pulses.
- The 1518-byte rows run 60 or 100 frames a point, so they bound the loss
  rate at a few percent, not at zero.
- The harness was written for the review and checked against Icarus; it
  is not a model of either standard. Its random draws are written out in
  `rxsim.cpp` (not left to the C++ library) and it is built without fused
  multiply-add, so the same seed gives the same frames on any machine.
- The 10BASE-T requirements (E1, E15) are unverified until IEEE 802.3 can
  be fetched.
