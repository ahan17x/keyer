![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/check/badge.svg)

# Keyer: a protocol emulator ASIC

<!-- AHAN: the first paragraph (what Keyer is and why, in your words). -->
**[First paragraph: Ahan writes this.]**

This repository is a cleaned-up release of a private development repository.

**In numbers** (the frozen chip; [docs/EVIDENCE.md](docs/EVIDENCE.md)
gives the command or workflow that checks each one):

- **Three cores at 60 MHz, 19 pins for firmware** beside a host SPI
  interface, in 8x4 Tiny Tapeout tiles of IHP's 130 nm CMOS5L process.
- **Timing met at all three corners at 60 MHz:** setup slack +9.517 /
  +7.617 / +2.079 ns (fast / typical / slow), hold +0.053 / +0.223 /
  +0.498 ns. **75.9 %** of the block used (56,862 standard cells and three
  SRAM macros). LVS, routing DRC and antenna errors 0; no slew,
  capacitance or fanout violation; Tiny Tapeout's precheck passes all ten
  checks.
- **105 protocols pass hidden tests** written from the protocol, not from
  the firmware: 45 of 45 wire protocols, the USB HID keyboard, and 59 of 60
  device and upper-layer protocols on top of UART, SPI, I2C and 1-Wire
  (what each group is: [Results](#results)).
- **111 cocotb tests** run the RTL. 71 of them compare it with an
  independently written golden model, every cycle from reset, on all three
  cores; the other 40 check its pads and registers against stated values.
- **56.3 billion fuzzed cycles, 0 divergences in the chip:** a separate
  QA session compared the frozen RTL (and, for 674 million of them, its
  gate-level netlist) with the model (as of 2026-12-27). Two reported
  differences were faults of the test harness ([docs/QA.md](docs/QA.md)).
- **Netlist equals RTL:** the hardened netlist's logic is proved
  equivalent to the RTL as synthesis reads it, 15,312 of 15,312 points,
  every flop paired (`lec` run 51929305443 on the freeze's layout run).
  Before the proof, the check refuses a netlist that is anything but
  library cells and memories joined by single wires with one driver each,
  and RTL that simulation and synthesis would read differently. A QA red
  team twice built wrong designs that passed an earlier version of the
  check (seven, then eighteen); the same run refused 32 of its designs,
  and they stay in the workflow as controls. What it does not cover (the
  SRAM macros' insides, timing, some differences between simulation and
  synthesis) is listed in [`formal/lec/README.md`](formal/lec/README.md).
- **Gate level:** 109 of the 111 tests run on the hardened netlist, and
  all 109 pass (two cannot run there, for stated reasons); 13 tests with
  the layout's delays pass at each of the three corners (`gl_full` run
  51659526282). A QA red team had found that these runs' checks could stay
  green on some failures; the gaps are fixed, the runs were repeated with
  the same result, and three planted faults (a floating output, a stuck
  program counter bit, delays twice the layout's) each fail as they must.
  Of the 109 hidden tests (the 105 protocols', the UART reference's and
  three for the serializer's SPI mode), a pre-registered draw of 12 passes with
  the layout's delays at all three corners; as an extension beyond that
  draw, so do the other 97 ([docs/GL_SDF.md](docs/GL_SDF.md)).
- **Mutation testing:** of 3,478 single-line faults in the frozen RTL,
  the tests and proofs catch 3,340 and none survives; 63 are proved
  equivalent by Yosys, 72 are judged equivalent on a written reason, one
  row each in `tools/mutate_equivalents.md`, and 3 do not compile.

**The timing proofs.** Each core's two threads
take turns, one clock cycle each; a thread's cycles are its *slots*. In
each core's instruction unit, whatever the program and whatever the unit's
inputs, a thread acts in its own slot and no other, every instruction
finishes in that slot except a short list of waits, each wait finishes in
the first slot its condition holds (`WAITD`, which waits for a deadline
on the thread's timer, exactly when the deadline is reached), and nothing
holds a thread back but those waits, the other thread's `STOP`
instruction, the host stopping or resetting it, and the loss of the first
slot after a start. This is machine-proved for every program and every
depth, on both kinds of core (`python3 formal/timing/run.py`;
`run.py --bugs` shows 47 planted bugs caught). At the core's
pin unit, also proved: the waits read the core's own pin, FIFO and serializer
flags; every pin-writing instruction changes the unit's outputs at the end of
exactly its slot, except a pin that another writer names in the same
cycle; and the host's write commands reach the thread they name, in the
cycle the contract states, from the SPI pins on. A QA red team twice
showed wrong designs passing the proofs (the first: a core whose every
pin edge was one cycle late); each of those designs is now refused. A third
look found two gaps that are left open and listed. Not
proved: the last wires between the core's ports and its pin unit, the strobes
and ticks from the instruction unit to the serializer and to capture, the
program memory's address path, the host interface's reads,
and the step from the parts to the whole, which is a written argument.
Values, the crossbar, the serializer's own pin timing, the SRAM macro and
silicon are not covered either ([docs/PROOFS.md](docs/PROOFS.md)). As a
demonstration of the method, three programs (`midi`, `tca6408a`,
`microwire`) are proved never to reach a `WAITD` late, for every input,
when the host starts them once.

## Keyer in one minute

Keyer is an entry for the [Jane Street protocol emulator ASIC
competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
for IHP's 130 nm CMOS5L process through Tiny Tapeout, in 8x4 tiles.

- **Three cores.** The chip is three small processors, each with two
  hardware threads, a 16-bit datapath, eight registers a thread and 98
  instructions, all 16 bits wide. (The documents call a core a *tile*;
  that is not Tiny Tapeout's unit of area.) Every instruction that does not
  wait takes exactly one slot of its thread; a wait (for a pin, a FIFO or
  the timer) takes a whole number of slots, and there are no caches or
  interrupts, so a program's timing can be read off its listing. A host
  loads programs over SPI. UART, SPI, I2C, CAN, JTAG, SWD and the rest are
  firmware on 19 pins (8 bidirectional, 5 inputs, 6 outputs). Core 0 has
  512 words of program memory; cores 1 and 2 have 256, and are the core of
  the chip's first three-core design with one fix.
- **A pin crossbar with pass-through and bit flips.** The host gives each
  output pin to one core, to several (a wired-AND bus) or to none.
  Pass-through copies any input pin to an output pin, re-sampled at 60 MHz:
  1 to 2 clock periods behind the input (17 to 33 ns), one direction,
  driven push-pull. The owning core can invert chosen bits on the way, so
  the chip can sit in the middle of a point-to-point line and flip a UART
  bit. On a shared bus such as I2C a third core can break a transfer
  instead, as a faulty device would (holding SDA low through the first
  address bit gives a NACK for addresses from 0x40 up). Outputs can also be looped
  back as inputs.
- **Capture and replay.** Each core can record four pins at a time as
  timestamped edges in its program memory (up to 511 on core 0, 255 on
  cores 1 and 2, less the firmware's words) and play them back, which makes
  the chip a small logic analyser and waveform generator. Capture uses the
  memory in the slots of an idle thread, so the core that records runs
  one thread; the core it records can run both.
- **A serializer** in each core does the bit level of low-speed USB (NRZI,
  40 clocks a bit at 60 MHz) and 10BASE-T (Manchester, 3 clocks a
  half-bit), with their CRCs (CRC-5, CRC-16 and CRC-32) in hardware. On
  core 0 it is also an SPI master in any SPI mode, up to 15 MHz.
- **10BASE-T line coding.** Core 0 receives a 10BASE-T frame, through an
  external comparator, into program memory (up to 454 bytes beside the
  echo program, so not a full 1518-byte frame) and can send a frame from
  memory at the line rate. This is simulated against the repository's own
  model of 802.3, 12 of whose 15 figures are not yet checked against the
  standard ([docs/info.md](docs/info.md), "Serializer").
- **60 MHz.** The chip is hardened at 60 MHz, and 60 MHz is the default
  clock of every firmware source.
- **Utilisation.** 75.9 % of the 8x4 block.

[docs/info.md](docs/info.md) is the datasheet. [docs/isa.md](docs/isa.md)
is the instruction set. [docs/SEMANTICS.md](docs/SEMANTICS.md) is the
cycle-exact contract the RTL and the model were both written from.

## How to try it

**In one minute, with Python alone** (Python 3.9 or later, nothing to
install; the repository's own assembler and cycle-exact golden model,
clocked at 12 MHz to keep the run short):

```sh
python3 tools/quickstart.py        # one core sends a line of UART; the bytes are decoded, a waveform is written
python3 tools/quickstart.py flip   # a second core flips one bit as it passes through; a third core receives it and reports the error
```

Each writes a `.vcd` waveform into the current directory. The same runs in
a browser: `python3 tools/playground.py build`, then
`python3 -m http.server -d site` and open
`http://localhost:8000/playground/` (the page loads Pyodide from a CDN, so
it needs a network connection).

With the full toolchain, in simulation (Python 3.11 or later, Icarus
Verilog and cocotb; a stock Mac's `python3` is 3.9, and
[docs/SETUP.md](docs/SETUP.md) has the install steps). On Ubuntu, install
`python3-venv`, `python3-dev` and `make` first:

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install cocotb pytest
python3 -m pytest tools/ -q          # assembler, golden model, firmware on the model (about 40 min)
cd test && make                      # cocotb: the RTL in lockstep with the golden model (about 40 min)
```

Both times are from a clean Ubuntu 24.04 machine in QA's test of
2026-12-24 (40 min 48 s and 38 min). The first now takes longer: 65 min for
4,284 cases on GitHub's runner on 2026-12-27.

Assemble a program and read its listing and its timing check:

```sh
python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing
```

With a chip on the Tiny Tapeout demo board, [docs/DAY_ONE.md](docs/DAY_ONE.md)
is the first hour: identity, a self-test of all three cores, UART both
ways, the chip recording its own UART, and I2C between two cores. Before
the chips arrive, `python3 tools/dayone/run.py` runs the same steps
against the chip model under MicroPython (it needs the `micropython`
binary: Ubuntu's `micropython` package, or `brew install micropython` on
a Mac; about one minute on Ubuntu and two to three and a half on a Mac in
QA's runs), and the `dayone` workflow checks that DAY_ONE.md still matches
what it prints.

## Results

- **Hardening.** The frozen chip's layout meets setup and hold at all
  three corners at 60 MHz (setup slack +9.517 / +7.617 / +2.079 ns, hold
  +0.053 / +0.223 / +0.498 ns), with no slew, capacitance, fanout or
  routing violation, LVS and antenna errors 0, and passes all ten of Tiny
  Tapeout's precheck checks; its gate-level test job passed (35 tests run
  through the pads alone, 71 skipped, 0 failed, of the 106 tests the
  suite had then; it has 111 now).
  [docs/AREA.md](docs/AREA.md) has every hardening run.
- **Protocols.** 105 protocols pass hidden tests: each test was written
  from the protocol's primary documents by a separate session that writes
  no firmware, and the session that wrote the firmware never saw it. Tier 1 is 45 wire protocols:
  every decoder of sigrok (an open-source protocol decoder suite) that
  reads logic lines and meets six stated rules, such as no more than 8 pins and
  a rate the chip can reach; 23 were left out, each with its reason
  ([docs/heldout.md](docs/heldout.md)). All 45 pass, and so does the USB
  HID keyboard. Tier 2 is sigrok's stacked decoders: 60 device and
  upper-layer protocols on top of UART, SPI, I2C and 1-Wire
  ([docs/catalogue.md](docs/catalogue.md)); 59 pass. Each test runs the
  firmware on the cycle-exact model at 60 and 50 MHz (a very slow
  protocol at a lower clock, its wire timing unchanged), and the
  `protocols` workflow also runs the firmware on the RTL, often at a
  lowered clock to keep the simulation short. The full list, with each
  protocol's rate and clock, is [docs/PROTOCOLS.md](docs/PROTOCOLS.md).
  [docs/faults.md](docs/faults.md) is the bit-flip matrix: which
  protocols catch a flipped bit.
- **Verification.** The golden model and the RTL were written from the
  contract independently. cocotb runs them in lockstep from reset on all
  three cores (71 of its 111 tests; the rest check stated values). Formal proofs cover the FIFO, the pin unit, the
  core's timer, control rules and thread select, capture and replay, the
  serializer and the crossbar, and prove cores 1 and 2 equal to the core
  they were taken from; the core's datapath, the host interface's
  reads and the top level have no formal proofs and rest on the lockstep
  tests. The
  timing proofs above cover each core's instruction unit, its pin unit
  and its host port, not the last wires to the pins, within the limits stated there ([docs/PROOFS.md](docs/PROOFS.md)). The hardened netlist is proved
  equivalent to the RTL as synthesis reads it (15,312 of 15,312 points;
  the limits of that check are in the list at the top). Mutation testing measures the suite itself
  (on the frozen RTL: 3,340 of 3,478 faults caught, 0 survivors, the
  rest equivalent or not a valid design; counts in
  [docs/EVIDENCE.md](docs/EVIDENCE.md)). A separate QA session fuzzed
  the RTL against the model for 56.3 billion cycles with 0 divergences
  in the chip (two reports, both the harness's) and ran a red team against the contract; how each of its findings was
  resolved is in [docs/VERIFICATION.md](docs/VERIFICATION.md).
- **Learning a format by listening (an experiment).** Given recordings
  of an unknown device's pins, each labelled with the bytes sent, a
  program on the host writes a Keyer program that sends new messages in
  that format. Twenty protocols were drawn by a public random beacon
  after the rules and a prediction (5 of 20) were pushed, and the learner
  was frozen before the run: it learned 8 of the 20 and declined 11. One,
  `dcf77`, is counted a fail because GitHub's artifact service failed
  before the learner ran; run again it passed 2 of 3 trials, a fail
  either way. All of it is in simulation. Every failure with its cause,
  and the disclosures (one of the learner's writers saw the layout of the
  `morse` case; one reading was added after the draw on a made-up speaker
  named `gray`; the drawn `morse` and `graycode` were both declined), are in
  [docs/LEARN.md](docs/LEARN.md).
- **Receive tolerance.** In simulation of the frozen RTL, the low-speed
  USB receiver keeps every packet with the transmitter's clock up to
  +6.8 % / -6.9 % off, where USB 2.0 asks a low-speed device to transmit
  within 1.5 %, and the 10BASE-T receiver with it +20 % / -25 % off
  ([docs/RX_TOLERANCE.md](docs/RX_TOLERANCE.md); the `rx_tolerance`
  workflow reproduces every figure).

## Limitations

What has not been done, plainly:

- **No silicon yet.** Nothing here has run on a fabricated chip.
- **The FPGA runs cover part of the claims.** The frozen three-core chip
  ran on a Tang Primer 25K board, at 50 MHz, from 2026-12-24 to
  2026-12-27. In a sweep of 60 protocols that Keyer sends, all 60 passed
  on the fourth filmed take; the three filmed takes before it did not
  pass. In a sweep of rows that it receives, 19 of 21 passed on the first run
  and all 21 on the second; they are the 21 of 51 such rows that the
  bench's pattern generator can play. From a 60 MHz build, a dock's Ethernet
  port linked to Keyer's 10BASE-T transmitter and received 5 of 5 frames in
  a single run, through two resistors: transmit alone, and not a compliant
  signal in level or shape. Receiving from a real port has not been tried.
  Every recorded run, practice and fails included, is in
  [docs/BENCH.md](docs/BENCH.md) section 8, with the methods, the
  tolerances and the trials outside the record; [docs/bench_1225.md](docs/bench_1225.md) lists those from
  2026-12-25 on.
  Three planned runs were not made. The Alhambra II build is synthesis and
  post-synthesis simulation, and was never run on a board.
- **Cores 1 and 2 are the older core.** They have 256 words, instruction
  set version 3, and no SPI master mode or 10BASE-T receive.
- **Gate-level simulation is new.** Before the freeze the gate-level job
  ran 35 of the 106 tests the suite then had (those that need nothing but the pads). The whole
  suite now runs on the netlist through the pads (109 of the 111 tests,
  all passing; two cannot run there, for the reasons in
  [docs/VERIFICATION.md](docs/VERIFICATION.md) section 7), and there the pads
  are compared, not the registers inside.
- **Proof with one assumption.** The proof that cores 1 and 2 equal the
  earlier core, with one fix, assumes that no host PC write lands in
  the cycle the other thread starts that thread
  ([docs/VERIFICATION.md](docs/VERIFICATION.md) section 6c).
- **One protocol withdrawn.** HDCP passed its hidden tier 2 test and was
  then taken out of the entry, because its specification says
  implementing it requires a licence; tier 2 counts it as a fail.
- **No general CRC unit.** The serializer computes CRC-5, CRC-16 and
  CRC-32 in hardware for USB and Ethernet frames
  ([docs/SERIALIZER.md](docs/SERIALIZER.md)). A separate, general CRC unit
  was built and then dropped before the freeze, because its lint check
  failed. The CRCs of other protocols (CAN's CRC-15, for example) are
  computed by the firmware.
- **Rates.** The bit-banged SPI master is mode 0 (core 0's serializer is
  an SPI master in any mode; the SPI slave takes modes 0 to 3). The I2C
  controller runs at 100 or 400 kHz, never above the rate asked: 396.8 kHz
  on a 50 MHz clock, and slower on a real bus by the time the lines take
  to rise (378.8 kHz measured on the FPGA board). Each program's rate is
  in [docs/info.md](docs/info.md), "Firmware in `fw/`".
- **10BASE-T receive jitter.** The receiver takes edges up to 16.5 ns
  off from one to the next, or 8 ns off on every edge. IEEE 802.3's
  receiver figure (13.5 ns; the standard could not be fetched, so it is
  unverified) is met if it applies to the time between two edges and not
  if it applies to each edge, as one test suite reads it
  ([docs/RX_TOLERANCE.md](docs/RX_TOLERANCE.md)).
- **CAN.** The CAN node runs at 250 kbit/s and has no error counters,
  bus-off, remote or overload frames, and no resynchronisation inside a
  frame.
- **Power-grid evidence is our own.** The power grid over the SRAM macros
  needs one waiver of a Tiny Tapeout check. Its
  connectivity is shown by this repository's `pdn_check`, not by the
  flow. Magic DRC runs outside the hardening job, and every marker it
  reports lies inside an SRAM macro's box
  ([docs/VERIFICATION.md](docs/VERIFICATION.md) section 7, "Power-grid
  connectivity"; [docs/AREA.md](docs/AREA.md)).

## How it was made

<!-- AHAN: the account of how the project was made, including how AI tools
were used. -->
**[How the project was made, including AI use: Ahan writes this.]**

## What the competition asks for, and where it is

| Asked for | Here |
|---|---|
| RTL | [`src/`](src/) (top: [`tt_um_ahan17x_keyer.v`](src/tt_um_ahan17x_keyer.v)) |
| Tests | [`test/`](test/) (cocotb, the RTL in lockstep with the golden model), [`tools/test_*.py`](tools/) (pytest), [`formal/`](formal/) |
| A passing GDS and precheck from the Tiny Tapeout flow | the [`gds` workflow](../../actions/workflows/gds.yaml); every run's numbers in [docs/AREA.md](docs/AREA.md) |
| Architecture documentation | [docs/info.md](docs/info.md) (datasheet), [docs/SEMANTICS.md](docs/SEMANTICS.md) (the cycle-exact contract), [docs/SERIALIZER.md](docs/SERIALIZER.md) |
| Instruction-set documentation | [docs/isa.md](docs/isa.md) |
| Assembler with example programs | [`tools/keyerasm.py`](tools/keyerasm.py), the programs in [`fw/`](fw/), the host driver [`tools/keyerhost.py`](tools/keyerhost.py) |
| Write-up of the verification approach | [docs/VERIFICATION.md](docs/VERIFICATION.md) |
| How AI tools were used | [How it was made](#how-it-was-made), and [docs/SUBMISSION.md](docs/SUBMISSION.md) |
| The check behind each number in this file | [docs/EVIDENCE.md](docs/EVIDENCE.md) |

## Layout

| Path | What |
|---|---|
| `src/` | Verilog RTL. `tt_um_ahan17x_keyer.v` is the top. `keyer_isa.vh` is generated from `tools/keyer_isa.py`. |
| `fw/` | Firmware, one file per program. Every file whose timing depends on the clock takes it from `CLK_HZ`, 60 MHz unless set with `-D`. |
| `tools/` | The encoding table (`keyer_isa.py`), the assembler and its timing check (`keyerasm.py`, `keytiming.py`), the golden model (`keyersim*.py`), the protocol models and the hidden tests (`tools/judges/`), the host driver, the mutation tool, and the pytest suites. |
| `test/` | cocotb tests, including the lockstep harness for all three cores. |
| `formal/` | SymbiYosys proofs and the equivalence and lineage checks. |
| `scripts/` | `check_all.sh` and the scripts behind the workflows (hardening report, power-grid and DRC checks). |
| `synth/` | Yosys area estimates. |
| `fpga/` | The FPGA builds ([docs/BENCH.md](docs/BENCH.md) is the bench record). |
| `site/` | The project's web page and the browser playground. |
| `docs/` | The datasheet, the ISA, the contract, the protocol list and the protocol pool ([heldout.md](docs/heldout.md), [catalogue.md](docs/catalogue.md)), the bit-flip matrix ([faults.md](docs/faults.md)), verification, the external facts with their sources, decisions and the bug ledger. |

`bash scripts/check_all.sh` runs every check except mutation testing,
which is the `mutation` workflow on GitHub.

## Credits

`librelane_plugin_sram_pdn.py` and `odb_stripes.py`, which power the SRAM
macros, are adapted from Ken Pettit's
[ihp-um-janestreet-prism](https://github.com/kdp1965/ihp-um-janestreet-prism)
(Apache-2.0); their headers say so. The block dimensions used before the
first hardening run came from published notes (Apache-2.0) credited in
[docs/AREA.md](docs/AREA.md), and every hardening run confirmed them. The protocol decoders the tests use are
sigrok's libsigrokdecode.

## License

Apache-2.0.
