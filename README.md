![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/check/badge.svg)

# Keyer: a protocol emulator ASIC

<!-- AHAN: the first paragraph (what Keyer is and why, in your words). -->
**[First paragraph: Ahan writes this.]**

This repository is a cleaned-up release of a private development repository.

<!--
Every number in this file comes from a row of docs/NUMBERS.md (QA's
inventory, one reproducer per number), named in a comment beside it.
"[re-count]" marks a number that NUMBERS.md has for an earlier commit
and that QA re-counts on the frozen tree (rtl-freeze) before this file is
final: replace each one with the re-counted value and remove the marker.
D-101 5.
-->

## Keyer in one minute

Keyer is an entry for the [Jane Street protocol emulator ASIC
competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
for IHP's 130 nm CMOS5L process through Tiny Tapeout, in 8x4 tiles.
<!-- N:R1, R2 -->

- **Three cores.** The chip is three small processors (tiles), each with
  two hardware threads, a 16-bit datapath, eight registers a thread and 98
  instructions in one 16-bit format. <!-- N:I6, R3, I2, I1 --> Every
  instruction takes exactly one slot of its thread, with no stalls, caches
  or interrupts, so a program's timing can be read off its listing. A host
  loads programs over SPI. UART, SPI, I2C, CAN, JTAG, SWD and the rest are
  firmware on the chip's 24 pins. <!-- N:R4 --> Tile 0 has 512 words of
  program memory; tiles 1 and 2 have 256, and are the tile of tag
  `keyer-s0` with one fix. <!-- N:I4 (fixed, see "Re-check") -->
- **A pin crossbar with pass-through and bit flips.** The host gives each
  output pin to one tile, to several (a wired-AND bus) or to none.
  Pass-through sends any input pin to an output pin with exactly two
  clocks of latency. <!-- N:I8 --> The owning tile can invert chosen bits
  on the way, so the chip can sit in the middle of a link and flip a UART
  bit or NACK an I2C byte. Outputs can also be looped back as inputs.
- **Capture and replay.** Each tile can record its pins as timestamped
  entries in program memory and play them back, which makes the chip a
  small logic analyser and waveform generator.
- **A serializer** in each tile does the bit level of low-speed USB (NRZI,
  40 clocks a bit at 60 MHz) and 10BASE-T (Manchester, 3 clocks a
  half-bit). <!-- N:I12, I13 --> On tile 0 it is also a fast SPI master
  (serializer mode 3).
- **10BASE-T receive.** Tile 0 receives a 10BASE-T frame through a
  comparator into program memory and can send a frame from memory at the
  line rate.
- **60 MHz.** The chip is hardened at 60 MHz, and 60 MHz is the default
  clock of every firmware source. <!-- N:I21 -->
- **Utilisation.** **[re-count]**% of the 8x4 block. <!-- N:S3 (76.2% on
  s3b's run 50219179772; re-count on the frozen tree's evidence run) -->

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

- **Hardening.** The frozen commit's evidence run meets setup and hold at
  all three corners at 60 MHz, with no slew, capacitance or routing
  violation, and passes Tiny Tapeout's precheck, LVS and the gate-level
  tests. **[re-count]** <!-- N:S3, S4, S7, V22, V17 (s3b's run 50219179772;
  re-count on the frozen tree's run) -->
- **Protocols.** **[re-count]** protocols pass hidden tests (judges)
  written from the protocol, not from the firmware: the 45 of the
  pre-registered tier 1 pool, the USB HID keyboard, and **[re-count]** of
  tier 2. <!-- N:PG5, PG6, PG7 --> The full list is
  [docs/PROTOCOLS.md](docs/PROTOCOLS.md).
- **Verification.** The golden model and the RTL were written from the
  contract independently. cocotb runs them in lockstep from reset on all
  three tiles (**[re-count]** tests). <!-- N:V8 --> Formal proofs cover
  the FIFO, the pin unit, the core, capture and replay, the serializer and
  the crossbar, and relate tiles 1 and 2 to tag `keyer-s0`. <!-- N:V10 -->
  Mutation testing measures the suite itself (**[re-count]** on the frozen
  RTL). <!-- N:V23 (re-count) --> A separate QA session fuzzed the RTL
  against the model for **[re-count]** cycles and ran a red team against
  the contract; how each of its findings was resolved is in
  [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Limitations

What has not been done, plainly:

- **No silicon yet.** Nothing here has run on a fabricated chip.
- **The current chip has not run on an FPGA.** The demo ran on a Tang
  Primer 25K with the single-tile chip frozen on 2026-12-11, not with the
  three-tile chip. The Alhambra II build is synthesis and post-synthesis
  simulation, and was never run on a board.
- **Tiles 1 and 2 are the older tile.** They have 256 words, instruction
  set version 3, and no SPI master mode or 10BASE-T receive.
- **Gate-level simulation covers part of the suite.** It runs the
  tests that do not read RTL internals, and no others: **[re-count]** of the cocotb
  tests. <!-- N:V17 -->
- **Untested at the limit.** The host SPI clock is specified up to clk/8,
  but no test runs it at exactly clk/8. <!-- N:I14 -->
- **Proof with one assumption.** The proof that tiles 1 and 2 equal tag
  `keyer-s0`'s tile, with one fix, assumes that no host PC write lands in
  the cycle the other thread starts that thread (DECISIONS D-100).
- **One protocol failed.** HDCP failed its hidden tier 2 test and was
  withdrawn. <!-- N:PG5, PG10 -->
- **No CRC hardware.** A serializer CRC unit was built and then dropped
  before the freeze, because its lint check failed (DECISIONS D-101).
  CRCs are left to the firmware.
- **Power-grid evidence is our own.** The power grid over the SRAM macros
  needs one waiver of a Tiny Tapeout check (DECISIONS D-055). Its
  connectivity is shown by this repository's `pdn_check`, not by the
  flow. Magic DRC runs outside the hardening job, and every marker it
  reports lies inside an SRAM macro's box (DECISIONS D-086).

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
