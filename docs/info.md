<!---
This file is used to generate your project datasheet.
-->

## How it works

Keyer is three small processors, built for bit-banging wire protocols and
named after the telegraph keyer: a program becomes precisely timed marks
and spaces on a wire. A host loads programs over SPI; each processor (a
**tile**: one of the chip's cores, not a unit of Tiny Tapeout area) runs
its program on two hardware threads with cycle-exact timing against the
chip's pins: 19 for firmware (8 bidirectional, 5 inputs, 6 outputs) beside
the 5 of the host interface. UART, SPI, I2C, JTAG, SWD, CAN and the
rest are firmware, so the chip stays reprogrammable after fabrication. A
capture-and-replay unit in each tile turns the same pins into a small logic
analyser and waveform generator, and a serializer engine does the bit level
of low-speed USB, 10BASE-T and an SPI master. The chip runs at 60 MHz.

**The chip at a glance** (`docs/SEMANTICS.md` is the cycle-exact
contract; section numbers below are its own)

| | Tile 0 | Tiles 1 and 2 |
|---|---|---|
| Threads | 2 | 2 |
| Program memory (an SRAM macro per tile) | 512 words of 16 bits | 256 words of 16 bits |
| Instruction set version (ID register, byte 1) | 4 | 3 |
| Longest capture or replay | 511 entries | 255 entries |
| Serializer modes | NRZI (USB), Manchester (10BASE-T), SPI master | NRZI, Manchester |
| Manchester receive | on input pin `ui[3 + k]` (a 10BASE-T receive pair through a comparator) | on the transmit pair |
| Capture and replay group 7: received bytes to memory, memory to the transmitter | yes | no |

Tiles 1 and 2 are the tile of the chip's first three-tile design with one
fix (section 19); tile 0 is the same tile widened to 512 words, with the
SPI master (15.8) and 10BASE-T receive (15.9). Everything below
holds for all three tiles unless it says otherwise. A host tells them
apart by the ID register's second byte.

**Processor** (one tile)

- Two barrel-interleaved threads: thread 0 executes on even clocks,
  thread 1 on odd. Every instruction that does not wait takes exactly one
  slot of its thread; a wait (for a pin, a FIFO, the serializer or the
  timer) takes a whole number of slots, and nothing else delays a thread
  (one exception at a thread's start, SEMANTICS 2.1). Taken branches cost
  nothing extra, and there are no caches or interrupts, so timing can be
  read off the listing. A full-duplex protocol
  is two straight-line programs.
- 16-bit datapath, eight registers per thread, 98 instructions, all 16
  bits wide (`docs/isa.md`). Pin instructions set and clear the 14 pins a core can drive (the 8
  bidirectional and the 6 outputs of the 19), and read, branch on and wait
  for any of the 24 pin numbers (the 19 and the five host pins), by level or by edge; inputs pass a
  two-flop synchroniser (two clocks of latency, exactly).
- Each thread has a 16-byte inbox and a 16-byte outbox to the host.
- A stopped thread is started by the host (CTRL) or by the other thread
  (`START`) and executes from its PC as written, also when a host PC write
  lands in the very cycle the other thread starts it (section 9).
- Bidirectional pins have a per-pin open-drain mode in which the tile can
  never drive the pad high (proved formally), which makes I2C and similar
  buses safe by construction, unless the host passes another pin through
  to that pad (PASS, below), which drives it push-pull.

**Three tiles, a front end and a pin crossbar** (sections 16 and 18)

- All three tiles run from the same clock and reset, so their cycle counts
  agree. Each has its own threads, program memory, FIFOs, timers, capture
  and serializer.
- The host front end adds six SPI registers:
  - **CORESEL (0x70)** selects which tiles a transaction reaches. After
    reset it selects tile 0 alone. Several tiles selected at once take the
    same writes, and a CTRL write starts their threads in the same cycle.
    A tile that is not selected reads CS_n (pin 10) as 1.
  - **IRQSRC (0x71)** says which tile raised the shared IRQ pin.
  - **OWN (0x72)** gives each output pin to one tile, to several (a
    wired-AND bus), or to none. After reset tile 0 owns every pin, so the
    chip behaves as a single tile.
  - **MCID (0x73)** reads back the number of tiles (3), then the front-end
    version (2).
  - **PASS (0x74)**, pass-through: any input pin goes to an output pin,
    re-sampled on the chip clock, two clocks after the chip samples it (a
    real edge appears 1 to 2 clock periods later, 17 to 33 ns at 60 MHz,
    plus the pads; `docs/LATENCY.md`). It carries one direction and drives
    the output push-pull. The pin's owning tile can invert chosen bits on
    the way (fault injection, XOR): it sets its own output to 1 for those
    bits (push-pull mode), so the chip in the middle of a point-to-point
    line such as UART flips a chosen bit. It cannot sit in-line on a bus
    that both ends drive, such as I2C (`docs/faults.md`).
  - **LOOP (0x75)**, internal loopback: one of the chip's `uo` outputs is
    fed back, in place of the pad, as input pin `ui[3 + j]` of every tile.
    Tiles can then read each other's output-only pins and talk with
    nothing wired outside.
  PASS and LOOP are off after reset.
- Every tile reads the real pad level of the bidirectional and input pins.
  Two tiles can therefore talk to each other over a shared open-drain
  `uio` pin (I2C controller and target, CAN nodes), with arbitration and
  clock stretching, as on a real bus. A third tile on the same bus can
  break a transfer as a faulty device would: `fw/i2c_meddle.s` holds SDA
  low through the first address bit, so for an address from 0x40 up the
  target reads another address and the controller sees a NACK.

**Deadline timer and timeouts** (sections 6 and 7)

- Each thread has a tick timer: `SETT` sets the tick period in clocks and
  restarts it, `NOW` counts ticks, `DEADLINE` is the next instant the
  program cares about. `WAITD k` waits until `NOW` reaches `DEADLINE + k`
  and advances the deadline by k, so one `WAITD 1` per bit puts every bit
  edge on the tick grid however many instructions the loop has. A loop
  that runs late completes its wait at once and still advances the
  deadline: it catches up without losing a tick or shifting the phase.
- Every pin and FIFO wait, and four serializer waits, have a timeout form
  (`WT0T WT1T WTRT WTFT POPT PUSHT`, `SERTXT SERTXCT SERRXT SERWTT`) that
  also completes when the deadline is reached and reports it in the carry
  flag (`SETD k`, the timed wait, `BCS handler`); `WAITD` and `DELAY` end
  by themselves, and `SERI` and `SERIC` (a byte from the instruction word)
  have no timeout form. A
  stuck bus cannot hang a thread: the I2C controller gives up on a clock
  stretched beyond 25 ms and reports status 0xFF to the host.

**Capture and replay** (section 14, `docs/CAPTURE.md`)

- Capture records timestamped edges on a group of four pins (under a watch
  mask) from a trigger condition on, as 16-bit entries `{delta[11:0],
  pins[3:0]}` in program-memory words the program does not use: 373 words
  are free next to a 139-word program on tile 0. The trigger is
  "the group matches a pattern under a mask after not matching", so an I2C
  START is one setting. An edge is never lost silently: if the two-entry
  queue overflows, a sticky flag is set and recording stops with a
  consistent prefix.
- Replay drives a recorded or host-written waveform on the masked pins of a
  group; entry k is applied exactly `delta` clocks after entry k-1, or the
  replay stops with a sticky underrun flag. Replay uses the normal pin
  rules, so open-drain pins stay safe.
- Both engines use the program memory only in the slots of a thread that is
  not running, so the firmware under test keeps its exact timing while it
  is being recorded, and a tile that captures runs its firmware on one
  thread: with both threads running, capture overflows after two queued
  entries. A capture holds up to 511 entries on tile 0 and 255 on tiles 1
  and 2, less the words the firmware uses; a gap of more than 4095 cycles
  (68 us at 60 MHz) between edges costs an extra entry. A thread can arm, stop and start them itself (`CAPC`),
  and the host can read the buffer back over SPI.
- On tile 0, group 7 is the serializer (15.9 c): a capture stores the bytes
  the receiver takes, a frame straight into memory, and a replay feeds
  bytes from memory to the transmitter at the line rate.
- The host driver reads a capture back as a timing listing and decodes it
  as UART, SPI, I2C, low-speed USB or 10BASE-T (`docs/CAPTURE.md` section
  5).

**Serializer** (section 15, `docs/SERIALIZER.md`)

One engine per tile does the bit level of coded serial lines, so firmware
works in bytes: a shift register clocked by the owning thread's timer, NRZI
or Manchester coding, bit stuffing, CRC-5 (receive check), CRC-16 and
CRC-32, J, K and SE0 on a pin pair `uio[2k]`, `uio[2k+1]`, sync and
end-of-frame detection and framing status. A frame is the bytes firmware
queues without a gap; the engine appends the CRC and the end of packet.
Every frame starts from the idle line: reconfiguring the engine in the
middle of a frame (an abort) returns the pair to idle in the same clock
cycle. The status word has a sticky overrun bit for a received byte or
frame end that firmware had not taken when the next frame started. The
engine is half duplex: a frame being received is abandoned, without a
flag, when firmware starts the transmitter.

- Low-speed USB runs at 60 MHz with 40 cycles a bit (exact) and at 50 MHz
  with 33 (1% off 1.5 Mbit/s).
- 10BASE-T needs a clock that is a multiple of 20 MHz: 60 MHz (3 cycles
  per half-bit), 40 or 20. At 50 MHz it would need 2.5, so
  `eth_10bt_tx.s` refuses to assemble. On tile 0 the Manchester receiver
  reads input pin `ui[3 + k]` (15.9 a), so the transmit pair and the
  receive pair are separate pins, as on a 10BASE-T port. What this is and
  is not: the line coding and framing of 10BASE-T, simulated against this
  repository's own model of 802.3 (transmit was also tried once into a real
  port: `docs/BENCH.md` 8.16), with most of the 802.3 figures that
  model uses not yet checked against the standard (`docs/FACTS.md`, rows
  E1 to E15). In simulation it takes every frame with each edge up to 8 ns
  off, against the standard's receiver figure of 13.5 ns (unverified;
  `docs/RX_TOLERANCE.md`). The comparator on the receive pair and the line driver and
  magnetics on the transmit pair are outside the chip. A received frame
  goes to the program memory left free by the firmware, one word a byte:
  up to 454 bytes next to the 58-word echo program, so a full-size
  1518-byte frame does not fit. At 60 MHz a link pulse is 67 ns, short of
  the nominal 100 ns (`fw/eth_10bt_tx.s`). The receiver re-times on every
  mid-bit edge, so it takes a transmitter clock +20 % / -25 % off and needs
  no accurate clock of its own, but it takes edges only up to 16.5 ns off
  from one to the next, which may fall short of 802.3's receiver figure
  (`docs/RX_TOLERANCE.md`). The NRZI receiver takes a low-speed USB
  transmitter +6.8 % / -6.9 % off (USB 2.0 allows a device 1.5 %).
- Tile 0 only, mode 3 is an SPI master (15.8): SCK on `uio[2k]`, MOSI on
  `uio[2k+1]`, MISO on `ui[3 + k]`, any SPI mode, either bit order; one
  byte goes out and one comes in per 16 ticks, and SCK is clk / (2 T) for
  a tick period T (15 MHz at T = 2; MISO's timing at that rate rests on an
  estimated pad delay, `docs/FACTS.md` C24). Chip select is an ordinary
  pin.

**Host interface** (section 10)

SPI slave, mode 0, MSB first, SCK at most clk/8, on `ui[0]` (SCK), `ui[1]`
(MOSI), `ui[2]` (CS_n) and `uo[0]` (MISO), with an interrupt output on
`uo[1]`. SCK must be low whenever CS_n changes. A transaction is a command
byte (bit 7 = write, bits 6:0 = register) and data bytes. Registers per
tile: thread run/stop and soft reset, status (running, halted, blocked),
PCs, program memory address and data, the four FIFOs and their levels,
open-drain mask, pin read-back, interrupt enables, and the capture and
replay configuration, control, status and counts; then the front end's six
above. The full map is in `docs/isa.md` sections 6 and 6a.

Three rules a board or a host program can rely on: MISO is 0 at all times
except while a read data byte is being shifted out (after reset, between
transactions, during every command byte and during writes), so the line can
be probed, but not shared: `uo[0]` is an output that is always driven; no transaction may be in progress when reset is
released (CS_n high from two clock cycles before `rst_n` rises; the host
driver `tools/keyerhost.py` parks the SPI pins around every reset it makes
and refuses a reset inside a transaction); and a `PINS` read returns the
three pin bytes and then a fourth byte of 0. Program memory is read back
only while both threads are stopped; what `IMEM_DATA` returns while a
thread runs is unspecified.

**Pins**

| Pads | Firmware pins | Use |
|---|---|---|
| `uio[7:0]` | 0-7 | bidirectional, push-pull or open-drain; the serializer's pairs (`uio[2k]`, `uio[2k+1]`) |
| `ui[2:0]` | 8-10 | host SPI: SCK, MOSI, CS_n (readable by firmware) |
| `ui[7:3]` | 11-15 | inputs; LOOP can feed a `uo` output back in place of `ui[3..7]`; tile 0's Manchester receive and SPI MISO on `ui[3 + k]` |
| `uo[0]`, `uo[1]` | 16, 17 | host SPI MISO and IRQ (firmware reads 0) |
| `uo[7:2]` | 18-23 | outputs |

**Firmware in `fw/`**

Each program whose timing depends on the clock takes it from one symbol,
`CLK_HZ` (60 MHz unless set with `-D`), and states its pins and limits in
its header; the rates below are at 60 MHz, from the headers. The
competition post names common UART rates, SPI modes 0 to 3 and I2C at 100
and 400 kHz as good targets (`docs/FACTS.md` C17): `uart.s` assembles for
any rate down to 12 cycles a bit; the bit-banged SPI master is mode 0
only, the SPI slave takes modes 0 to 3 (`-D SPI_MODE=`), and tile 0's
serializer is an SPI master in any mode; the I2C controller runs at 100
kHz or, with `-D I2C_HZ=400000`, at 400 kHz (396.8 kHz on a 50 MHz clock),
never above the rate asked, with each mode's minimum bus times checked in
simulation (`tools/judges/test_fwjudge_i2c_master.py`); a real bus is
slower by the time its lines take to rise; the I2C target keeps up with a
controller far faster than 400 kHz in its tests. The ones the
datasheet uses, and those that show the engines:

| File | What it does | Pins |
|---|---|---|
| `uart.s` | full-duplex 8N1 UART, one thread per direction, 43 words; 115200 baud by default (`-D BAUD=`) | TX `uo[2]`, RX `ui[3]` |
| `spi_master.s` | SPI master, mode 0, frames from the host; SCK 2 MHz by default, up to clk/20 (3 MHz) | SCK `uo[3]`, MOSI `uo[4]`, CS_n `uo[5]`, MISO `ui[4]` |
| `i2c_master.s` | I2C controller: start, repeated start, stop, write with ACK check, read, clock stretching with a 25 ms timeout; 117 words; SCL 100 kHz by default, 400 kHz with `-D I2C_HZ=400000` (396.8 kHz at 50 MHz) | SCL `uio[2]`, SDA `uio[3]` (open-drain) |
| `pca9571.s` | I2C target: an NXP PCA9571 output expander (address 0x25, one register) | SCL, SDA set with `-D SCL=`, `-D SDA=` |
| `capture_demo.s` | thread 1 records thread 0's I2C transaction and replays it | the I2C pins |
| `spi_slave.s` | SPI slave, modes 0 to 3 (`-D SPI_MODE=`, 0 by default): received bytes to the host, queued reply bytes out, MISO tri-stated when deselected, resynchronises after an aborted frame (in modes 1 and 3 a byte cut short in its eighth clock pulse can still be reported, when SCK returns to idle one core cycle after CS_n rises: `docs/PROTOCOLS.md`, "Limits, stated"); SCK up to clk/20 | SCK `ui[3]`, MOSI `ui[4]`, CS_n `ui[5]`, MISO `uio[0]` |
| `i2c_slave.s` | I2C target behaving like a 24Cxx EEPROM: pointer write, sequential and current-address reads, repeated START, clock stretching, bus timeout; the contents are a table in program memory (up to 64 bytes) that the host loads | SCL `uio[2]`, SDA `uio[3]` (open-drain) |
| `can.s` | CAN 2.0A node at 250 kbit/s: 11-bit identifiers, 0 to 8 data bytes, bit stuffing, CRC-15, ACK, bitwise arbitration, automatic retransmission; 256 words. Not implemented: error counters, bus-off, remote and overload frames, and resynchronisation inside a frame (hard sync on the start of frame only, so the nodes' clocks must agree to about 0.1 %). One tile is one node, and tiles share the bus | bus `uio[0]` (open-drain), `uo[2..6]` between its two threads |
| `jtag_master.s` | JTAG master: TAP reset, IR and DR scans of 1 to 256 bits; TCK 500 kHz by default, up to clk/36 | TCK `uo[3]`, TMS `uo[4]`, TDI `uo[5]`, TDO `ui[4]` |
| `swd.s` | ARM Serial Wire Debug host: connect sequence, any DP or AP read or write with ACK and parity handling; SWCLK 1 MHz by default, up to clk/24 | SWCLK `uo[3]`, SWDIO `uio[0]` (pull-up) |
| `ps2_host.s` | PS/2 host: device frames with parity, framing and timeout checks, commands with the device's ACK checked | CLK `uio[0]`, DATA `uio[1]` (open-drain) |
| `ws2812.s` | WS2812B LED strip driver at 800 kbit/s, frames streamed through the inbox, underrun reported | DOUT `uo[2]` |
| `usb_ls_device.s` | Low-speed USB device on the serializer: bus reset, SETUP/IN/OUT on endpoint 0 with data toggles and ACK/NAK/STALL, CRC-5 and CRC-16 checked, GET_DESCRIPTOR, SET_ADDRESS, SET_CONFIGURATION, everything else STALLed; responses within the 2 to 6.5 bit times USB allows. 253 words, one thread, so it fits every tile. Simulated against a USB host model only | D+ `uio[0]`, D- `uio[1]` (1.5 kOhm pull-up on D- outside) |
| `eth_10bt_tx.s` | 10BASE-T transmit on the serializer: link pulses every 16 ms, and Ethernet frames (preamble, SFD, broadcast destination, fixed source and EtherType 0x88B5, up to 15 payload bytes from the host plus padding or filler up to a 1474-byte frame, CRC-32). 88 words, one thread. Simulated against a Manchester/Ethernet receiver model; on an FPGA, one real port linked to it and received five frames through a 100 ohm resistor in each line (`docs/BENCH.md` 8.16), which is not a compliant signal: that needs a line driver and magnetics. The link pulse is 67 ns at 60 MHz (nominal 100 ns) | TX+ `uio[0]`, TX- `uio[1]` |
| `eth_10bt_echo.s` | tile 0: every 10BASE-T frame received with a good FCS is sent back behind a fresh preamble; the frame goes to memory and back through capture and replay group 7, so the firmware touches no byte. 58 words; frames up to 454 bytes | TX+ `uio[0]`, TX- `uio[1]`, RX `ui[3]` (from a comparator) |
| `spi_ser_master.s` | tile 0: full-duplex SPI master on serializer mode 3, the bytes of a frame back to back. 28 words | SCK `uio[0]`, MOSI `uio[1]`, MISO `ui[3]`, CS_n `uo[5]` |

`docs/PROTOCOLS.md` lists the protocols written for the chip, each with
its words, clock and the hidden test that passed it (a test written from
the protocol by a session that never saw the firmware); the other files in
`fw/` are demos and engine examples.

**Verification**

The behaviour is defined cycle by cycle in `docs/SEMANTICS.md`. A Python
model and the RTL were written from it independently and run in lockstep
from reset in simulation, all three tiles, every cycle compared, with all
host traffic mirrored. Every firmware program is checked against a model
of its peer that knows only the protocol, and the USB and Ethernet models
against published CRC values, a published Ethernet frame and USB packets
built by hand; sigrok's own protocol decoders read the recorded pads too.
The assembler bounds the instruction slots that can precede each timed
wait on every path it can follow and compares them with the deadline
(`keyerasm.py --check-timing`); every program in `fw/` passes it, and the
74 sites in 39 programs it cannot bound (for example after a computed
jump, or a wait on the host) carry a written reason in place of a
bound (`; timing:`). The FIFO, the pin unit, the
core's timer, control rules and thread select, the capture and replay
engines, the serializer and the crossbar carry formal proofs (the core's
datapath, the host interface and the top level do not); the 256-word tiles are
proved equivalent to that earlier tile (with its one fix, under one stated
assumption) and tile 0 to it under a stated constraint (section 17). The
hardened netlist is proved equivalent to the RTL as synthesis reads it
(what the check does not cover is listed in `formal/lec/README.md`), 109 of the 111 cocotb
tests also run on the gate-level netlist (the lockstep ones comparing every
output pad with the chip model each cycle), and
the test suite itself is measured by mutation testing. A separate QA
session ran a model-against-RTL fuzz farm and a red team against the spec;
`docs/VERIFICATION.md` has the layers, what each found, how each QA finding
was resolved, and the commands.

## How to test

Everything below needs only the Tiny Tapeout demo board (its RP2350 is the
host), a PC with Python 3 and `mpremote` (`pip install mpremote`), and this
repository. `docs/DAY_ONE.md` is the same hour in more detail, with what to
do when a step fails.

The driver `tools/keyerhost.py` runs under MicroPython on the board and
bit-bangs the host SPI on `ui[0..2]` and `uo[0]` (SCK GP17, MOSI GP18, CS_n
GP19, MISO GP33: `ui` is GP17-24, `uo` is GP33-40 on the demo board). On
the PC, `python3 tools/keyerhost.py ...` assembles where needed and runs
each command on the board with `mpremote resume`; lines starting with
`>>>` are typed at the board's prompt (`mpremote resume repl`, left with
`Ctrl-]` before the next PC command). Always go through `keyerhost.py` or
`mpremote resume`: a plain `mpremote` command soft-resets the board's
interpreter. The first command selects the project through the board's
SDK, holds it in reset, sets the clock to 60 MHz and releases the reset
with the SPI pins parked; `reset` resets it again on purpose. `--core K`
sends one command to tile K and puts the tile select back afterwards.
Words, bytes, addresses and masks on the command line are hex; thread
numbers and `--option` values are decimal.

**Where the outputs come from.** No fabricated chip exists yet. (The
three-tile chip has run as an FPGA build on a Tang Primer 25K, not on the
demo board: `docs/bench_1225.md`.) The outputs below are those of `python3 tools/dayone/run.py`:
the board half of `keyerhost.py` running in MicroPython, its pins wired to
the three-tile chip model, and the PC half as on a PC. `python3
tools/dayone/run.py --check-doc docs/info.md` checks every console block
of this file against what runs, as the `dayone` workflow does for
`docs/DAY_ONE.md`.

**The clock.** The chip is hardened at 60 MHz. The board driver
(`keyerhost.CLOCK_HZ`) and every firmware's `CLK_HZ` default to it. Every firmware takes its timing from that one
symbol, set when it is loaded, so the same file runs at another clock: to
run at 50 MHz, build with `-D CLK_HZ=50000000` and clock the project at 50
MHz too (`BoardTransport(clock_hz=50000000)`; `--clock 50000000` for a
capture listing). The cocotb test bench assembles at 50 MHz (48 for USB,
40 for 10BASE-T) and its sigrok recordings use those clocks; the chip's
behaviour is counted in cycles, so the clock only sets the firmware's
constants. The demo board makes the project clock from 120 MHz with
integer dividers, so 60 MHz is exact (docs/FACTS.md C15). Its accuracy is
the board crystal's: one board measured +92 ppm, other boards will differ,
and 10BASE-T transmit needs the clock within +-100 ppm (the FAQ's example),
so for the Ethernet transmit firmware drive the clock pin from a dedicated
oscillator.

**Step 1.** Identity, nothing connected to the pins:

```console
$ python3 tools/keyerhost.py id
id 0x4B version 4
$ python3 tools/keyerhost.py mcid
tiles 3 front end version 2
```

`0x4B` is `K`; version 4 is tile 0's instruction set.

**Step 2.** Self-test of each tile:

```console
$ python3 tools/keyerhost.py selftest
selftest passed, ISA version 4
$ python3 tools/keyerhost.py --core 1 selftest
selftest passed, ISA version 3
$ python3 tools/keyerhost.py --core 2 selftest
selftest passed, ISA version 3
```

Each checks the ID register, writes and reads back the tile's whole
program memory (512 words on tile 0, 256 on tiles 1 and 2) and both
PCs, runs an echo program through both FIFOs with more data than they
hold, and replays a waveform on `uo[2]`/`uo[3]` while capturing it.

**Step 3.** UART with the board as the other end, no wiring: the RP2350's UART1 can
drive `ui[3]` (GP20 is UART1 TX) and listen on `uo[4]` (GP37 is UART1
RX), so the firmware is loaded with its transmit pin moved from `uo[2]`
to `uo[4]` (pin 20); `CLK_HZ` gives the divider for 115200 baud (521
at 60 MHz, 434 at 50). `load` stops both threads, writes the program and
sets both PCs to 0; thread 1 starts at the receiver, word 0x0F:

```console
$ python3 tools/keyerhost.py load fw/uart.s -D TX=20
loaded 43 words
$ python3 tools/keyerhost.py pc 1 0F
pc1 = 0x0F
$ python3 tools/keyerhost.py run 3
running [1, 1]
```

Then at the board's prompt:

```console
>>> from machine import UART, Pin
>>> import keyerhost, time
>>> u = UART(1, baudrate=115200, tx=Pin(20), rx=Pin(37))
>>> keyerhost.main(["push", "0", "48", "65", "6C", "6C", "6F"])
pushed 5
>>> u.read()
b'Hello'
>>> u.write(b"Keyer")
5
>>> keyerhost.main(["pop", "1"])
4B 65 79 65 72
```

The chip sent "Hello" and the board's UART received it; the board sent
"Keyer" and the chip's receiver put it in thread 1's outbox. With a wire
from `uo[2]` to `ui[3]` instead (no `-D TX`), `push 0 ...` then `pop 1`
returns the bytes through the chip's own transmitter and receiver.

**Step 4.** The chip records its own UART and the PC decodes it, no wiring. The
capture engine writes in the slots of a thread that is not running, so
the transmitter runs alone; the capture watches group 5 (pins 20-23,
the transmitter is bit 0), triggers when the line falls (pattern `0`
under mask `1`) and records 64 entries at word 0x40, above the 43-word
firmware:

```console
$ python3 tools/keyerhost.py run 1
running [1, 0]
$ python3 tools/keyerhost.py capture 5 1 0 1 40 40
armed
$ python3 tools/keyerhost.py push 0 4B
pushed 1
$ python3 tools/keyerhost.py capture disarm
disarmed
$ python3 tools/keyerhost.py stop
stopped
$ python3 tools/keyerhost.py capture listing --clock 60000000 --names 0=TX
capture: group 5 (pins 20-23), 64 entries, 234010 cycles = 3900.167 us at 60 MHz
  idx    cycle         us delta  p23 p22 p21 p20=TX  change
    0        0      0.000     0    -   -   -      0  trigger
    1      522      8.700   522    -   -   -      1  TX rise
    2     1564     26.067  1042    -   -   -      0  TX fall
...
$ python3 tools/keyerhost.py capture decode uart --bit 0 --period 521 --clock 60000000
uart (line bit 0 = pin 20; 521 cycles per bit, 8N1): 1 bytes, 0 errors
  @0 (0.000 us) 4B 'K'
```

The listing has the start bit, the edges of `0x4B` and the stop bit
with their times; one bit is 520 or 522 cycles, the divider's 521 on
average. `capture read --save F` keeps the entries, and `capture decode
uart --file F ...` decodes them later without the board.

**Step 5.** I2C, a controller and a target on one bus inside the chip. Tile 0 runs
the I2C controller and tile 1 a PCA9571 target moved to the
controller's pins (SCL `uio[2]`, SDA `uio[3]`); `own` gives those two
pins to both tiles, so each is the wired AND of two open-drain drivers.
Only the pull-ups are outside: the RP2350's own, on GP27 and GP28
(whether they are strong enough is unverified, docs/FACTS.md T48; if
`pop` shows `01` or `FF`, fit 4.7 kOhm to 3.3 V). At the board's
prompt:

```console
>>> from machine import Pin
>>> scl = Pin(27, Pin.IN, Pin.PULL_UP); sda = Pin(28, Pin.IN, Pin.PULL_UP)
```

Then on the PC (tile 0 also captures the bus: group 0, SCL bit 2 and
SDA bit 3 under mask `C`, triggered by a START, pattern `4`; 0x75
entries at word 0x8B, above the firmware, a layout that would fit a
256-word tile too):

```console
$ python3 tools/keyerhost.py --core 0 load fw/i2c_master.s
loaded 117 words
$ python3 tools/keyerhost.py --core 1 load fw/pca9571.s -D SCL=2 -D SDA=3
loaded 56 words
$ python3 tools/keyerhost.py own 01 01 03 03 01 01 01 01 01 01 01 01 01 01
own 01 01 03 03 01 01 01 01 01 01 01 01 01 01
$ python3 tools/keyerhost.py --core 1 run 1
running [1, 0]
$ python3 tools/keyerhost.py --core 0 capture 0 C 4 C 8B 75
armed
$ python3 tools/keyerhost.py --core 0 run 1
running [1, 0]
$ python3 tools/keyerhost.py --core 0 push 0 01 03 02 4A A5 02 01 03 01 4B 04 01 02 03 00
pushed 15
$ python3 tools/keyerhost.py --core 0 pop 0
00 00 A5 00
$ python3 tools/keyerhost.py --core 1 pop 0
A5
$ python3 tools/keyerhost.py --core 0 capture disarm
disarmed
$ python3 tools/keyerhost.py --core 0 stop
stopped
$ python3 tools/keyerhost.py --core 0 capture decode i2c --clock 60000000
i2c (scl bit 2 = pin 2, sda bit 3 = pin 3): 2 transfers, 0 errors
  @0 (0.000 us)          START   0x25 W ACK : A5 ACK
  @11710 (195.167 us)    STOP
  @12718 (211.967 us)    START   0x25 R ACK : A5 NACK
  @24460 (407.667 us)    STOP
$ python3 tools/keyerhost.py reset
reset
```

The 15 bytes pushed are the controller's bytecode (the header of
`fw/i2c_master.s`): START, write `4A A5` (address 0x25, then the
register value), STOP, START, write `4B` (address 0x25, read), read one
byte, STOP, and a write of no bytes whose status tells the host the
STOP is done. The controller's outbox holds the two write statuses (0:
ACKed), the byte read back and that status; the target's holds the value
written to its register. The controller runs SCL at 100 kHz by default
(`tools/test_fw.py` measures it); `-D I2C_HZ=400000` runs it at 400 kHz. The hard reset at the end gives every pin back to
tile 0. `replay 0 C 8B 0` would play the recording back on the same
pins, and `fw/capture_demo.s` does the capture and the replay from
thread 1. `docs/CAPTURE.md` section 5 has every option of the
`capture` commands and the SPI, USB and 10BASE-T decoders.

**Step 6.** In simulation, without hardware: `bash scripts/check_all.sh` runs the
model's tests, the cocotb suite (the driver's self-tests and the
capture-decode steps among them) and the formal proofs; `cd test &&
make` runs the cocotb suite alone; `python3 tools/dayone/run.py
--check-doc docs/info.md` replays the steps above (MicroPython needed).

## External hardware

None. Steps 1 to 5 use the demo board alone. For the other firmware:
pull-up resistors (4.7 kOhm) on any bidirectional pin used in open-drain
mode (I2C on `uio[2]`/`uio[3]`, PS/2 on `uio[0]`/`uio[1]`, SWDIO on
`uio[0]`); a wire or a USB-UART adapter on `uo[2]`/`ui[3]`; an SPI flash or
sensor on `uo[3..5]`/`ui[4]`; an I2C device on `uio[2]`/`uio[3]`; a JTAG or
SWD target on `uo[3..5]`/`ui[4]`/`uio[0]`, an SPI or I2C master, a PS/2
keyboard, a WS2812B strip on `uo[2]` (through a 3.3 V to 5 V level
shifter); for the serializer firmware a 1.5 kOhm pull-up on `uio[1]` and a
USB host for the low-speed device, and for 10BASE-T a line driver and
magnetics on the transmit pair and a comparator from the receive pair to
`ui[3]`. A logic analyser is useful to see the replayed waveforms.
