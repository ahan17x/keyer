# Outside cores: Keyer under test against widely used open-source cores (F-013 c)

Pre-registered on 2026-12-21, before any test of the kind exists. The
list, the rule and the prediction below are fixed by the commit that adds
this file; results go in section 5 and change none of them. Keyer is the
thing under test: a hang or a silent wrong result on Keyer's side is a
Keyer bug, fixed in the firmware or listed for the hardware session. No
upstream drafts are written for these cores; a core that clearly
misbehaves gets one line in `docs/FACTORY_LOG.md`.

## 1. The list

Ten cores from nine public repositories, I2C, SPI, UART and CAN, chosen
from a survey of nineteen (2026-12-21, by a subagent: fetched, pinned and
compiled with Icarus 13). The rule for the choice: widely used or from a
long-standing public collection (OpenCores through its `freecores` GitHub
mirror, Alex Forencich's, nandland's); Verilog that Icarus 13 compiles; a
licence that lets this project fetch and simulate the core (MIT, the
OpenCores notice, LGPL). Left out: GPL cores (ZipCPU's wbi2c and wbuart32,
WangXuan95's CAN, ultraembedded's UART), so that nothing of theirs has to
be argued about; CTU CAN FD (VHDL, and its licence at the pinned commit is
non-commercial); cores that do not compile (ben-marshall's UART) or need
a stub file (OpenCores simple_spi); and a second copy of a role already
covered by a better-known core (nandland's UART, ultraembedded's SPI).
No competition entry is on the list.

No file of these cores enters this repository. `scripts/outside_cores.sh`
fetches each at its pinned commit into `~/.cache/keyer-outside/`, and the
tests compile them from there. `docs/FACTS_PROTOCOLS.md` section
"Outside cores" quotes each licence (OC1 to OC9).

| # | Core (top) | Repository @ commit | Licence | Role of the core | Keyer's side (firmware) |
|---|---|---|---|---|---|
| 1 | `i2c_master` | alexforencich/verilog-i2c @ a65be40 | MIT | I2C controller (repeated start; waits on a stretched SCL) | target, `fw/i2c_slave.s` |
| 2 | `i2c_slave` | alexforencich/verilog-i2c @ a65be40 | MIT | I2C target (stretches SCL until it has a byte) | controller, `fw/i2c_master.s` |
| 3 | `i2c_master_top` (OpenCores I2C, Herveille) | freecores/i2c @ 3b067f0 | OpenCores notice | I2C controller (repeated start, clock stretching, arbitration) | target, `fw/i2c_slave.s` |
| 4 | `i2cSlave` (Fielding) | freecores/i2cslave @ ffe84e9 | LGPL-2.1+ | I2C target, eight registers at 0x3C | controller, `fw/i2c_master.s` |
| 5 | `SPI_Master_With_Single_CS` | nandland/spi-master @ 1ab5819 | MIT | SPI master, mode 0 | slave, `fw/spi_slave.s` |
| 6 | `SPI_Slave` | nandland/spi-slave @ e12af34 | MIT | SPI slave, mode 0 (Icarus `-g2012`) | master, `fw/spi_master.s` and `fw/spi_ser_master.s` (serializer mode 3) |
| 7 | `spi_top` (OpenCores SPI, Srot) | freecores/spi @ 1b8aa4c | LGPL-2.1+ | SPI master, mode 0 | slave, `fw/spi_slave.s` |
| 8 | `uart` (`uart_tx`, `uart_rx`) | alexforencich/verilog-uart @ 1b867e5 | MIT | UART 8N1, reports framing and overrun errors | both directions, `fw/uart.s` |
| 9 | `uart_top` (OpenCores 16550) | olofk/uart16550 @ dbc4d72 | LGPL-2.1+ | 16550 UART, 8N1 here; LSR reports framing, parity, overrun | both directions, `fw/uart.s` |
| 10 | `can_top` (OpenCores CAN, SJA1000-compatible, Mohor) | freecores/can @ 470f0e7 | LGPL-2.1+ | CAN 2.0A node: ACKs, error frames, retransmission | node, `fw/can.s` |

## 2. The setup

One cocotb test module per pair, in a test folder of its own (not the
template's `test/Makefile`, whose sources are the chip's): a Verilog top
holds the three-tile Keyer RTL (`src/`, as in `test/`) and the core,
both clocked at 50 MHz, the board's clock. The core's register or stream
interface is driven by the test as its own documentation describes (the
16550 like a 16550 driver, the CAN core like an SJA1000, the stream
cores by valid and ready); Keyer is driven through its host interface as
`tools/keyerhost.py` does. Each pin of the protocol is one wire; an
open-drain line is the AND of every side's drive, released to 1 as by a
pull-up. Keyer's firmware runs on tile 0, at the rates its header gives
(I2C 100 kHz, UART 115200 baud, SPI the core's clock within the slave's
limit, CAN 250 kbit/s).

**Part A, interoperability.** Twenty transfers a pair, with data from a
seeded generator (seed 20261221), in every direction the pair allows: for
I2C and SPI writes and reads, for UART each side sending, for CAN each
side sending (and once both at the same time, so that arbitration decides).
**Pass:** every transfer completes and the data match on both sides; no
side reports an error.

**Part B, Keyer's recovery.** Faults one at a time, on the line from the
core into Keyer, through crossbar v2 as in `docs/faults.md` section 1: the
core's output enters on ui7, the crossbar passes it (PASS, with tile 1's
XOR) to a uio pad the protocol firmware does not use, and that pad is
wired to the Keyer pin the firmware reads (for an open-drain line, the
passed copy is the core's contribution to the wired-AND). Tile 1 runs
`fw/fault_at.s` to invert the line once, at a time and for a length chosen
from a clean run of the same transfer, as faults.md rule 3 does. Then a
clean transfer follows. **Pass:** Keyer's firmware reports the fault to
the host where the protocol lets a receiver detect it, never hangs,
recovers without a reset, and the next clean transfer passes as in Part
A. Where the protocol has no check (a data bit of UART 8N1, of I2C, of
SPI), a different byte is the protocol's answer, not a Keyer bug; the
next clean transfer must still pass.

| Protocol | Fault | The protocol lets Keyer detect it |
|---|---|---|
| UART (8, 9) | B1 a data bit inverted | no (8N1 has no parity) |
| | B2 the stop bit inverted | yes: a framing error |
| | B3 the first half of the start bit inverted (the start edge half a bit late) | no |
| I2C, Keyer the controller (2, 4) | B4 the target's ACK of the address inverted | yes: a NACK |
| | B5 the target's ACK of a written byte inverted | yes: a NACK |
| | B6 a bit of a byte the target sends inverted | no |
| | B7 SCL held low by the target's side for longer than Keyer's stretch timeout | yes: a timeout |
| I2C, Keyer the target (1, 3) | B8 a bit of the controller's address byte inverted | no (on Keyer's side: not addressed, no ACK) |
| | B9 one extra short low pulse on SCL inside a byte | no |
| SPI, Keyer the slave (5, 7) | B10 a MOSI bit inverted | no |
| | B11 one extra SCK pulse inside a byte | no |
| | B12 CS_n high for one bit time inside a frame | no (an aborted frame, which `fw/spi_slave.s` drops) |
| SPI, Keyer the master (6) | B13 a MISO bit inverted | no |
| CAN (10) | B14 a bit of the core's data field inverted | yes: a CRC, stuff or bit error |
| | B15 the core's ACK of Keyer's frame inverted | yes: no ACK, Keyer sends again |

## 3. The prediction

Written from the firmware headers and the cores' documentation, before
any test runs.

- **Part A: 10 of 10 pairs pass.** The weakest points: the nandland SPI
  slave needs its clock at least four times SCK (50 MHz against Keyer's
  250 kHz to 1 MHz: met); Keyer's SPI slave needs SCK at most clk / 20
  (the masters are set to it); the CAN core's bit timing has to be set to
  250 kbit/s at 50 MHz with the sample point near Keyer's 7/8, and Keyer
  does not resynchronise inside a frame (both run from one clock here, so
  this should not matter).
- **Part B: every fault recovers (no hang, the next clean transfer
  passes), and Keyer reports every fault the protocol lets it detect,
  except B2.** `fw/uart.s`'s receiver pushes the data byte and has no way
  to report a framing error to the host: predicted **one Keyer bug**,
  B2 on both UART cores, fixed in the firmware (a status the host can
  read) and the pair run again. B4 and B5 are reported by
  `fw/i2c_master.s`'s status byte, B7 by its 0xFF, B14 by `fw/can.s`'s
  record status (bit 0 or a non-zero CRC) and B15 by its 0x02 and the
  automatic retry.
- **The cores** (not under test, recorded as seen): the OpenCores CAN core
  sends an error frame for B14 and retransmits; alexforencich's UART
  pulses `rx_frame_error` when Keyer's stop bit is low (never, in Part A).

## 4. What is not done here

- No core is changed, apart from a define the core itself offers (the
  16550's 8-bit bus, the CAN core's Wishbone option) and the include path
  the CAN core needs for its `timescale.v`.
- No result here is a statement about the cores: they are the reference
  Keyer is held against.
- Nothing runs on the FPGA board: these are RTL simulations.

## 5. Results

Run again on 2026-12-27, after `fw/i2c_master.s` and `fw/spi_slave.s` were
reworked (exact I2C rates, SPI modes 0 to 3; docs/PROTOCOLS.md): the pairs
that use them, 2, 4, 5 and 7 of Part A and B_2, B_4, B_5 (both) and B_7
of Part B, with the commands of `test/outside/README.md`: all nine pass.
Pairs 2 and 4 of both parts were run once more that evening on the merged
master (620cba2): 20 writes and 20 reads each, and B4 to B7 on both, all
pass.
The tables below are the runs of 2026-12-21, on the files as they were.

### Part A (2026-12-21)

Run with `cd test/outside && make all` (`test/outside/README.md`):
Keyer's three-tile RTL (NCORES 3, MEM512 1, as `src/config.json`), the
pair's firmware on tile 0 assembled for 50 MHz, the core and Keyer in one
Verilog top, both at 50 MHz; Icarus 13, cocotb 2.1. Twenty transfers in
each direction, all data, lengths, addresses and IDs from
`random.Random(20261221)`. A transfer is 1 to 4 bytes (I2C: a write of
pointer or register address plus 1 to 4 data bytes, or a read of 1 to 4
bytes; CAN: one frame of 0 to 8 data bytes). An SPI frame is full duplex,
so each frame counts as one write and one read. 25.6 min for all ten.

| # | Pair (core / Keyer) | Result | Passed | Note |
|---|---|---|---|---|
| 1 | alexforencich `i2c_master` / `fw/i2c_slave.s` | pass | 20 writes, 20 reads | the target applies each write to its table as its header says; the reads return what the writes left |
| 2 | alexforencich `i2c_slave` / `fw/i2c_master.s` | pass | 20 writes, 20 reads | every Keyer status byte 0; the core marked each write's last byte with tlast and took exactly the bytes read |
| 3 | OpenCores I2C `i2c_master_top` / `fw/i2c_slave.s` | pass | 20 writes, 20 reads | no RxACK or AL in the core's SR |
| 4 | Fielding `i2cSlave` / `fw/i2c_master.s` | pass | 20 writes, 20 reads | every Keyer status byte 0; the core's registers 0 to 3 match each write |
| 5 | nandland `SPI_Master_With_Single_CS` / `fw/spi_slave.s` | pass | 20 writes, 20 reads | SCK clk / 20; see below on CS_n timing |
| 6 | nandland `SPI_Slave` / `fw/spi_master.s` and `fw/spi_ser_master.s` | **fail** | `spi_master.s`: 20 writes, 0 reads; `spi_ser_master.s`: 20 writes, 20 reads | the core's side, below |
| 7 | OpenCores SPI `spi_top` / `fw/spi_slave.s` | pass | 20 writes, 20 reads | SCK clk / 20 (DIVIDER 9); see below on CS_n timing |
| 8 | alexforencich `uart` / `fw/uart.s` | pass | 20 each way, full duplex | no frame or overrun strobe from the core |
| 9 | OpenCores 16550 `uart_top` / `fw/uart.s` | pass | 20 each way, full duplex | divisor 27; no error bit in any LSR read |
| 10 | OpenCores CAN `can_top` / `fw/can.s` | pass | 20 frames each way, 1 arbitration | IR showed no error, RXERR and TXERR 0; Keyer's records all good |

**Against the prediction: 9 of 10, not 10 of 10. The failure is on the
core's side, not Keyer's.** Pair 6 with `fw/spi_master.s` at 1 MHz: all 20
reads came back as the core's reply bits one bit late, with the first bit
twice (0xE4 read as 0xF2; across a multi-byte frame the whole bit stream
shifts). `fw/spi_ser_master.s` samples the last pad value before the
falling edge (SEMANTICS 15.8), which is also legal for mode 0, and reads
the core correctly. Keyer's firmware is not changed for this. Under
section 1's rule this core earns one line in `docs/FACTORY_LOG.md`.

The cause, corrected on 2026-12-26 after QA's check (QA finding F1;
`test/qa/outside/nandland_spi_slave/run.sh` on branch `qa`, which runs
the pinned core as published and with one-line changes). This page first
gave the rising edge as the cause. QA's runs separate two defects in the
pinned `SPI_Slave.v`:

- **The cause of the late read seen in simulation is the TX bit
  counter.** While CS_n is high the counter restarts at 7 (line 158),
  and the preload (line 192) already drives bit 7 on MISO until the first
  SCK edge. The first edge then loads bit 7 again, so every later bit
  comes one SCK period late. In QA's runs, the core with only its MISO
  block moved to the falling edge still reads F2h for E4h in mode 0, and
  the core with only the counter restarted at 6 reads the right byte in
  modes 0, 1 and 2.
- **The rising edge is a separate hazard, in hardware only.** The core
  updates MISO on SCK's rising edge (line 154, `always @(posedge
  w_SPI_Clk ...)`, while that block's closing comment says negedge), the
  edge a mode-0 master samples on. Whether such a master gets the old
  bit or the new one then depends on hold time. A zero-delay simulation
  does not show this. Pair 6's top counted all 160 of the core's MISO
  changes at a rising edge and none at a falling edge.

In QA's runs the core as published also fails in modes 1 and 2 the same
way (F2h for E4h) and reads correctly in mode 3; `w_CPOL` is computed
and never used. Pair 6 here ran mode 0 only.

Observations that are not failures:
- **CS_n timing in pairs 5 and 7.** Neither SPI master core meets two of
  the minimums in `fw/spi_slave.s`'s header, and neither core has a
  parameter for them. CS_n low to the first SCK rising edge was 11 cycles
  (nandland) and 10 (OpenCores), against the header's 20. The last SCK
  fall to CS_n high was 1 cycle with nandland, against the header's 2.
  All 40 checks passed in each pair anyway. By the header's own timing, a
  1-cycle CS_n hold can lose a frame's last byte in some phases, so this
  is a margin question for Keyer's slave, not settled by these 20 frames.
- **CAN arbitration.** Keyer's 0x015 beat the core's 0x063. The core lost
  at ID bit 4 (ALC 0x04), received Keyer's frame and then sent its own.
  Keyer's OUTBOX1 showed 1 for every frame and no 2.
- **The cores were held in reset until Keyer's firmware ran.** Keyer's
  uo2 drives 0 from reset until `fw/uart.s` sets TX high (its header says
  so), so a UART core out of reset earlier would see a break.

### Part B (2026-12-21)

**In short: the test found two bugs in Keyer's firmware. Both are fixed
and both rows were rerun; all 27 rows pass now.**

| Bug | Row | Found | Fixed | Rerun |
|---|---|---|---|---|
| `fw/uart.s` gave a byte with a low stop bit to the host unmarked (FACTORY_LOG FB-023) | B2, pairs 8 and 9 | first run, as predicted | e732328: the stream is marked as termios PARMRK marks it | B1 to B3 pass on both pairs |
| `fw/can.s` started its 11-bit count 2.7 bits late after an error flag and missed the core's first retransmission (FB-024) | B14, pair 10 | first run, not predicted | 68f224e: the record is padded during the flag | B14, B15, Part A pair 10 pass |

The details are below.

Run with `cd test/outside && make partb` (`test/outside/README.md`, Part
B): the same tops as Part A, with the line under test taken through the
crossbar as section 2 says. The core's drive enters on ui7. Tile 1's
PASS, with its XOR, puts it on uio4, which no pair's firmware uses. The
uio4 pad goes to the Keyer pin the firmware reads; for an open-drain line
it is the core's share of the wired-AND. Tile 1 runs `fw/fault_at.s`, with
SRC a pin whose first change starts the transfer (SCL, CS_n, SCK, the CAN
bus or the UART line).

Each row is one cocotb test from reset, in four runs of the same transfer:
1. A clean run with the XOR clear. It gives the transfer's edges and
   `fault_at.s`'s overheads.
2. The same run with tile 1 asked for the chosen flip, XOR still clear.
   `fault_at.s`'s overhead moves by about 2 cycles with the delay asked
   for, so this run gives the exact correction.
3. The fault, with the XOR set. It must land within one cycle of the
   cycle asked for (faults.md rule 7), on a transfer that matched the
   clean run up to the flip.
4. The next clean transfer, checked as in Part A.

The tests report every cycle relative to the reference pin's first change.
30.6 min for all of Part B (11 builds, 27 rows: B1 to B12 on two pairs each, B13 to B15 on one).

| Row | Pair | Fault (start, length in cycles) | What the core saw | What Keyer reported | Hung | Next clean | Result |
|---|---|---|---|---|---|---|---|
| B1 | 8 | data bit 4 of the second 0x55, 6484, 432 (one bit) | (sender) | outbox 0x55 0x45 | no | pass | pass |
| B1 | 9 | the same, 6481, 432 | (sender) | 0x55 0x45 | no | pass | pass |
| B2 | 8 | stop bit of the second 0x55, 8212, 432 | (sender) | 0x55 0x55, no error | no | pass | **fail: Keyer bug** |
| B2 | 9 | the same, 8209, 432 | (sender) | 0x55 0x55, no error | no | pass | **fail: Keyer bug** |
| B3 | 8 | first half of the second start bit, 4324, 216 | (sender) | 0x55 0xAA | no | pass | pass |
| B3 | 9 | the same, 4321, 216 | (sender) | 0x55 0x55 | no | pass | pass |
| B4 | 2 | the target's address ACK, 4300, 532 | sent nothing | status 1 | no | pass | pass |
| B4 | 4 | the same, 4316, 530 | no register written | status 1 | no | pass | pass |
| B5 | 2 | the ACK of data byte 1, 9112, 532 | kept byte 0 only | status 2 | no | pass | pass |
| B5 | 4 | the same, 9128, 530 | register 0 written | status 2 | no | pass | pass |
| B6 | 2 | bit 3 of read byte 0, 6650, 534 | nothing | status 0, 0x22 read as 0x32 | no | pass | pass |
| B6 | 4 | the same, 17010, 534 | nothing | status 0, 0x43 read as 0x53 | no | pass | pass |
| B7 | 2 | SCL held low from 6620 for 1,300,000 (26 ms), by the top | nothing | 0xFF | no | pass | pass |
| B7 | 4 | the same | nothing | 0xFF | no | pass | pass |
| B8 | 1 | address bit 3, 1644, 506 | missed_ack (address and both data bytes) | nothing (not addressed); bus idle | no | pass | pass |
| B8 | 3 | the same, 1801, 550 | no ACK at address and both data bytes | nothing; bus idle | no | pass | pass |
| B9 | 1 | 24-cycle SCL low pulse in data byte 1, 11042, 24 | missed_ack once | 0x83 stored as 0x81 | no | pass | pass |
| B9 | 3 | the same, 11963, 24 | arbitration lost, then busy with no STOP | 0x83 stored as 0x81; SDA held low 29.5 ms until its bus timeout | no | pass | pass |
| B10 | 5 | MOSI bit 3 of byte 1, 228, 22 | MISO as sent | 0x18 0x34 (0x24 sent) | no | pass | pass |
| B10 | 7 | the same, 223, 22 | MISO as sent | 0x18 0x34 | no | pass | pass |
| B11 | 5 | extra 24-cycle SCK pulse in byte 1 (SCK clk / 100), 1115, 24 | 0xE4 0x25 (0x22 sent) | 0x18 0x22 | no | pass | pass |
| B11 | 7 | the same, 1113, 24 | 0xE4 0x25 | 0x18 0x22 | no | pass | pass |
| B12 | 5 | CS_n high in byte 1, 226, 22 | 0xE4 0x2F | 0x18 only (the partial byte dropped) | no | pass | pass |
| B12 | 7 | the same, 221, 22 | 0xE4 0x2F | 0x18 only | no | pass | pass |
| B13 | 6b | MISO bit 3 of byte 0, 162, 50 (one bit) | MOSI as sent | 0xF4 0x22 (0xE4 sent) | no | pass | pass |
| B14 | 10 | data bit 31 (raw bit 32), 6399, 200 | bit error, error flag, sent again twice; TXERR 23 | an error record, then the frame good; the first retransmission missed | no | pass | **fail: Keyer bug** |
| B15 | 10 | the core's ACK, 9010, 198 | the first copy discarded (Keyer's error flag), the retransmission received | OUTBOX1 2 then 1; an error record, then good | no | pass | pass |

**Against the prediction:**
- **The prediction held for B2.** `fw/uart.s` gave the byte with a low
  stop bit to the host like any other, on both cores.
- **B14 was not predicted.** `fw/can.s` missed the core's first
  retransmission after the error frame.
- Every other row went as predicted. No row hung. The next clean transfer
  passed after every fault, with no reset.

**The two Keyer bugs, as the first run found them.** Both are fixed in
the firmware since; the fixes and the reruns follow the two entries.

- **B2, `fw/uart.s`.** On a low stop bit, `rx_frame_error` pushes the
  byte like any other, and the host cannot tell. The outbox carries only
  8-bit bytes, and the receiving thread can push only to its own outbox.
  The smallest change marks the stream in band, as termios PARMRK does:
  - on a framing error, push 0xFF 0x00 and then the byte;
  - push a received 0xFF as 0xFF 0xFF.

  The host parser in `tools/keyerhost.py` changes with it. The UART rows
  should be run again after that change.
- **B14, `fw/can.s`.** After the error flag, `err` waits out the six flag
  bits and then pads and flushes the record. Only after that does
  `e_int` call `init` and count 11 recessive bits. Here the combined
  error flag ended 9,420 cycles after the faulted frame's SOF. `e_int`
  started 9,956 cycles after it, so the count began 536 cycles (2.7 bits)
  late. The core's retransmission started on time, 11 bits after the
  flag, at 11,620. Keyer took its SOF as a dominant bit inside the 11
  and started counting again (`e_i0` at 11,742). It neither acknowledged
  nor recorded that frame. The core saw no ACK and sent a third time;
  Keyer took that one (`rx_sof` at 27,414) and recorded it good. On a
  bus where another node acknowledges the retransmission, Keyer would
  lose the frame and record nothing of it.

  The smallest change: pad and flush the record during the six flag
  bits, before the `waitd CAN_BIT` loop. WAITD's deadline absorbs the
  time, and the padding takes about 540 cycles against the flag's 1,200.
  The 11-bit count then starts at the flag's end, as the file's own
  comment ("Then the bus must be recessive for 11 bits") intends.

**The fixes and the reruns (2026-12-21).**
- **B2 fixed in `fw/uart.s`.** The receiver now marks its stream as
  POSIX termios does with PARMRK set (`docs/FACTS_PROTOCOLS.md` OC10): a
  byte with a low stop bit arrives as 0xFF 0x00 byte, a data byte 0xFF
  as 0xFF 0xFF. `tools/keyerhost.py` `uart_unmark()` reads it back. This
  changes the host protocol for 0xFF only; the tests that send 0xFF
  through `uart.s` (`tools/test_fw.py`, `tools/test_fw_xbar_v2.py`,
  `test/test.py`'s two loopbacks) now expect the doubled byte, and
  `tools/test_fw.py` `test_uart_rx_framing_error_is_marked` covers the
  mark on the golden model. Rerun: B1 to B3 pass on both pairs, the
  faults landing on the same cycles. B2's outbox is 0x55 0xFF 0x00
  0x55, which unmarks to 0x55 0x55 with a framing error on byte 1.
- **B14 fixed in `fw/can.s`.** The record is padded and flushed while
  the flag is on the bus, so the 11-bit count starts where the flag
  ends. The padding is the same; only its place moves. On the golden
  model, the first error record matches the old firmware's byte for
  byte in 990 cases: every raw bit 1 to 99 of five frames, at 60 and
  50 MHz. A pad longer than the flag lengthens the flag instead of
  delaying the count, so every node still counts from the same
  recessive edge. The longest flag is 10.4 bits at 60 MHz and 12.5 at
  50 MHz, for an error just after a DLC of 8 is seen (80 bits to pad).
  The same sweep found it, and `tools/test_fw_can.py`
  `test_error_flag_with_the_longest_pad` keeps it. That is under the 13
  dominant bits a node tolerates after starting its own flag
  (`docs/FACTS_PROTOCOLS.md` OC11), so no other node's error count rises
  because of it. The firmware is still 256 words; a faster byte-wise pad
  did not fit. Rerun: B14 and B15 pass. In B14 the core's first
  retransmission is now acknowledged and recorded good: two frames on
  the bus, none missed, the error record and then the good frame.
- **After the fixes: 27 of 27 rows pass (the first run: 24 of 27).** Part A's pairs 8, 9 and 10
  were run again with the fixed firmware and pass (their UART checks now
  expect a data byte 0xFF doubled).

**Where the rows differ from section 2 as written, and why:**
- **B7 is made by the top, not the crossbar.** The top's `hold_scl`
  holds the target side's SCL drive low for 26 ms. `fault_at.s`'s width
  is 16 bits (at most 65,535 cycles, 1.3 ms at 50 MHz), and
  `fw/i2c_master.s`'s stretch timeout is 25 ms, so one inversion cannot
  outlast it. Pair 4's core never drives SCL at all, so a held SCL has
  to come from outside the core either way.
- **B11 runs SCK at clk / 100.** Pair 5 has its own build (HALF 50) and
  pair 7 uses DIVIDER 49. At clk / 20 the SCK low phase is 10 cycles,
  which cannot hold the shortest pulse `fault_at.s` lands (22 cycles,
  rule 7) and still leave Keyer its 10-cycle minimum on each side. With
  SCK through the crossbar, the top delays MOSI and CS_n by the
  crossbar's 2 cycles.
- **Pair 5's B11 top delays CS_n by 3 cycles instead.** Pair 5's master
  raises CS_n 1 cycle after its last SCK fall, against
  `fw/spi_slave.s`'s stated minimum of 2. At clk / 100 Keyer then lost a
  frame's last byte in a control run with the XOR left clear
  (`PARTB_DRY=1`), so the failure was not caused by the fault. This
  answers Part A's open margin question: a 1-cycle CS_n hold can lose a
  byte. The cause is the core missing a minimum Keyer documents, not a
  Keyer bug.
- **B10 to B12 put the fault in byte 1** (around SCK rise 11). Byte 0's
  bit 3 starts 70 cycles after CS_n falls, under `fault_at.s`'s shortest
  delay of 80.
- **Widths.** B10 and B12 last 22 cycles, `fault_at.s`'s shortest landed
  width, against an SCK period of 20, so "one bit time" is 22 cycles
  there. B9's pulse is 24 cycles.
- **B15's window is wider than the pulse it inverts.** It runs from 12
  cycles into the core's ACK pulse to 10 cycles past it. The core follows
  Keyer's SOF only to within one time quantum (10 cycles), so between
  runs its ACK moves by up to 10 cycles. The "unchanged up to the flip"
  check takes that tolerance for this row. For pair 3 it takes 1 cycle:
  the OpenCores I2C master's SDA moves by one cycle against SCL between
  runs.
- **The UART rows send a fixed 0x55 0x55, not seeded data.** It gives a
  regular edge grid to place the faults on.
- **CAN rows read the outboxes during the transfer.** B14 and B15 read
  them every 10 bit times. A faulted frame's record and its
  retransmission's record add up to more than OUTBOX0's 16 bytes
  (SEMANTICS 8).

Observations that are not failures:
- **B9 on pair 3: Keyer held SDA low for 29.5 ms.** The extra SCL pulse
  put Keyer's bit count one ahead, so it drove its ACK while the master
  sent a 1. The OpenCores master lost arbitration and stopped clocking.
  Keyer then held SDA low (1,474,634 cycles) until `fw/i2c_slave.s`'s
  bus timeout (29 to 30 ms) released it, which is the behaviour its
  header documents. The alexforencich master (pair 1) kept clocking, so
  the bus did not stay held there.
- **Pair 4's core has no reset value for its registers.** Registers it
  has not been written read X.
