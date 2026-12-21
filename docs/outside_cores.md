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

None yet.
