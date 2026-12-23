![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/check/badge.svg)

# Keyer: a protocol emulator ASIC

<!-- AHAN: the first paragraph (what Keyer is and why, in your words). -->
**[First paragraph: Ahan writes this.]**

This repository is a cleaned-up release of a private development repository.

**In numbers** (the frozen chip; [docs/EVIDENCE.md](docs/EVIDENCE.md)
gives the command or workflow that checks each one):

- **Three cores, 24 pins, 60 MHz**, in 8x4 Tiny Tapeout tiles of IHP's
  130 nm CMOS5L process.
- **Timing met at all three corners at 60 MHz:** setup slack +9.517 /
  +7.617 / +2.079 ns (fast / typical / slow), hold +0.053 / +0.223 /
  +0.498 ns. **75.9 %** of the block used (56,862 standard cells and three
  SRAM macros). LVS, routing DRC and antenna errors 0; no slew,
  capacitance or fanout violation; Tiny Tapeout's precheck passes all ten
  checks.
- **105 protocols pass hidden tests** written from the protocol, not from
  the firmware: 45 of 45 in tier 1, the USB HID keyboard, and 59 of 60 in
  tier 2.
- **111 cocotb tests** run the RTL in lockstep with an independently
  written golden model, every cycle from reset, on all three tiles.
- **9.17 billion fuzzed cycles, 0 divergences:** a separate QA session
  compared the frozen RTL (and, for 106.8 million of them, its gate-level
  netlist) with the model (as of 2026-12-23).
- **Netlist equals RTL:** the hardened netlist is proved equivalent to the
  RTL, 15,312 of 15,312 points, every flop paired (locally and in the
  `lec` workflow, which reruns it after every layout run).
- **Gate level:** [pending: gate-level] of the 111 tests pass on the
  hardened netlist (109 can run there, two cannot); 13 tests with the
  layout's delays pass at each of the three corners (locally; on GitHub:
  [pending: gate-level]).
- **Mutation testing:** [pending: mutation] of the frozen RTL's 3,111
  mutants killed or proved equivalent.

## Keyer in one minute

Keyer is an entry for the [Jane Street protocol emulator ASIC
competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
for IHP's 130 nm CMOS5L process through Tiny Tapeout, in 8x4 tiles.

- **Three cores.** The chip is three small processors (tiles), each with
  two hardware threads, a 16-bit datapath, eight registers a thread and 98
  instructions in one 16-bit format. Every
  instruction takes exactly one slot of its thread, with no stalls, caches
  or interrupts, so a program's timing can be read off its listing. A host
  loads programs over SPI. UART, SPI, I2C, CAN, JTAG, SWD and the rest are
  firmware on the chip's 24 pins. Tile 0 has 512 words of
  program memory; tiles 1 and 2 have 256, and are the tile of the first
  three-tile design (git tag `keyer-s0`, 2026-12-16) with one fix.
- **A pin crossbar with pass-through and bit flips.** The host gives each
  output pin to one tile, to several (a wired-AND bus) or to none.
  Pass-through sends any input pin to an output pin with exactly two
  clocks of latency. The owning tile can invert chosen bits
  on the way, so the chip can sit in the middle of a link and flip a UART
  bit or NACK an I2C byte. Outputs can also be looped back as inputs.
- **Capture and replay.** Each tile can record its pins as timestamped
  entries in program memory and play them back, which makes the chip a
  small logic analyser and waveform generator.
- **A serializer** in each tile does the bit level of low-speed USB (NRZI,
  40 clocks a bit at 60 MHz) and 10BASE-T (Manchester, 3 clocks a
  half-bit), with their CRCs (CRC-5, CRC-16 and CRC-32) in hardware. On
  tile 0 it is also a fast SPI master (serializer mode 3).
- **10BASE-T receive.** Tile 0 receives a 10BASE-T frame through a
  comparator into program memory and can send a frame from memory at the
  line rate.
- **60 MHz.** The chip is hardened at 60 MHz, and 60 MHz is the default
  clock of every firmware source.
- **Utilisation.** 75.9 % of the 8x4 block.

[docs/info.md](docs/info.md) is the datasheet. [docs/isa.md](docs/isa.md)
is the instruction set. [docs/SEMANTICS.md](docs/SEMANTICS.md) is the
cycle-exact contract the RTL and the model were both written from.

## How to try it

**In one minute, with Python alone** (nothing to install; the
repository's own assembler and golden model):

```sh
python3 tools/quickstart.py        # one core sends a line of UART; the bytes are decoded, a waveform is written
python3 tools/quickstart.py flip   # a second core flips one bit as it passes through; a third core receives it and reports the error
```

The same runs in a browser in [`site/playground/`](site/playground/)
(`python3 tools/playground.py build`, then serve `site/`).

With the full toolchain, in simulation (Python 3, Icarus Verilog and cocotb):

```sh
pip install cocotb pytest
python3 -m pytest tools/ -q          # assembler, golden model, firmware on the model
cd test && make                      # cocotb: the RTL in lockstep with the golden model
```

Assemble a program and read its listing and its timing check:

```sh
python3 tools/keyerasm.py fw/uart.s -l /tmp/uart.lst --check-timing
```

With a chip on the Tiny Tapeout demo board, [docs/DAY_ONE.md](docs/DAY_ONE.md)
is the first hour: identity, a self-test of all three tiles, UART both
ways, the chip recording its own UART, and I2C between two tiles. Before
the chips arrive, `python3 tools/dayone/run.py` runs the same steps
against the chip model under MicroPython, and the `dayone` workflow
checks that DAY_ONE.md still matches what it prints.

## Results

- **Hardening.** The frozen chip's layout meets setup and hold at all
  three corners at 60 MHz (setup slack +9.517 / +7.617 / +2.079 ns, hold
  +0.053 / +0.223 / +0.498 ns), with no slew, capacitance, fanout or
  routing violation, LVS and antenna errors 0, and passes all ten of Tiny
  Tapeout's precheck checks; its gate-level test job passed (35 tests run
  through the pads alone, 71 skipped, 0 failed, of the 106 that run had).
  [docs/AREA.md](docs/AREA.md) has every hardening run.
- **Protocols.** 105 protocols pass hidden tests (judges)
  written from the protocol, not from the firmware: the 45 of the
  pre-registered tier 1 pool, the USB HID keyboard, and 59 of the 60 of
  tier 2. The full list is
  [docs/PROTOCOLS.md](docs/PROTOCOLS.md).
- **Verification.** The golden model and the RTL were written from the
  contract independently. cocotb runs them in lockstep from reset on all
  three tiles (111 tests). Formal proofs cover
  the FIFO, the pin unit, the core, capture and replay, the serializer and
  the crossbar, and prove tiles 1 and 2 equal to the tile they were taken
  from. The hardened netlist is proved equivalent to the RTL (15,312 of
  15,312 points). Mutation testing measures the suite itself
  ([pending: mutation] on the frozen RTL). A separate QA session fuzzed
  the RTL against the model for 9.17 billion cycles with 0 divergences
  and ran a red team against the contract; how each of its findings was
  resolved is in [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Limitations

What has not been done, plainly:

- **No silicon yet.** Nothing here has run on a fabricated chip.
- **The current chip has not run on an FPGA.** An FPGA build ran on a
  Tang Primer 25K board on 2026-12-14 and 2026-12-15: the single-tile chip
  frozen on 2026-12-11 (bring-up, self-test, an OLED, LEDs, a buzzer and a
  full song, recorded and checked; [docs/BENCH.md](docs/BENCH.md) sections
  2 and 4). The three-tile chip has been built for that board, and its
  bench runs are written but not yet done. The Alhambra II build is
  synthesis and post-synthesis simulation, and was never run on a board.
- **Tiles 1 and 2 are the older tile.** They have 256 words, instruction
  set version 3, and no SPI master mode or 10BASE-T receive.
- **Gate-level simulation is new.** Before the freeze the gate-level job
  ran 35 of the 106 tests (those that need nothing but the pads). The whole
  suite now runs on the netlist through the pads ([pending: gate-level]
  of the 111 tests pass; two cannot run there, for the reasons in
  [docs/VERIFICATION.md](docs/VERIFICATION.md) section 7), and there the pads
  are compared, not the registers inside.
- **Untested at the limit.** The host SPI clock is specified up to clk/8,
  but no test runs it at exactly clk/8.
- **Proof with one assumption.** The proof that tiles 1 and 2 equal the
  earlier tile, with one fix, assumes that no host PC write lands in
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
| `fw/` | Firmware, one file per program. Every file takes its clock from `CLK_HZ`, 60 MHz unless set with `-D`. |
| `tools/` | The encoding table (`keyer_isa.py`), the assembler and its timing check (`keyerasm.py`, `keytiming.py`), the golden model (`keyersim*.py`), the protocol models and judges, the host driver, the mutation tool, and the pytest suites. |
| `test/` | cocotb tests, including the lockstep harness for all three tiles. |
| `formal/` | SymbiYosys proofs and the equivalence and lineage checks. |
| `docs/` | The datasheet, the ISA, the contract, the protocol list, verification, the external facts with their sources, decisions and the bug ledger. |

`bash scripts/check_all.sh` runs every check except mutation testing,
which is the `mutation` workflow on GitHub.

## License

Apache-2.0.
