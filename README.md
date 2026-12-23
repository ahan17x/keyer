![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/check/badge.svg)

# Keyer: a protocol emulator ASIC

Entry for the [Jane Street protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/).
IHP 130 nm CMOS5L through Tiny Tapeout, 8x4 tiles.

Keyer is three pin-oriented CPUs (tiles), each with two threads and a
16-bit datapath, named after the telegraph keyer: a program becomes
precisely timed marks and spaces on a wire. A host loads programs over SPI;
the threads bit-bang UART, SPI, I2C, CAN, JTAG, SWD, PS/2, WS2812 and the
protocols of [docs/PROTOCOLS.md](docs/PROTOCOLS.md) on the chip's 24 pins
with cycle-exact timing, and a serializer engine in each tile does the bit
level of low-speed USB and 10BASE-T (tile 0 also receives 10BASE-T into
memory and is an SPI master). Tile 0 has 512 words of program memory,
tiles 1 and 2 have 256; a pin crossbar shares the pins between the tiles,
passes inputs through to outputs with fault injection and loops outputs
back as inputs. The clock is 60 MHz. See [docs/info.md](docs/info.md) for
the overview, [docs/DAY_ONE.md](docs/DAY_ONE.md) for the first hour with a
chip on the demo board and [docs/isa.md](docs/isa.md) for the instruction
set.

**Try it in one minute, with Python alone** (nothing to install; the
repository's own assembler and golden model):

```sh
python3 tools/quickstart.py        # one core sends a line of UART; the bytes are decoded, a waveform is written
python3 tools/quickstart.py flip   # a second core flips one bit as it passes through; a third core receives it and reports the error
```

The same runs in a browser in [`site/playground/`](site/playground/)
(`python3 tools/playground.py build`, then serve `site/`).

**What the competition asks for, and where it is** (the post's FAQ, "What
do I submit?"; [docs/FACTS.md](docs/FACTS.md) C5):

| Asked for | Here |
|---|---|
| RTL | [`src/`](src/) (top: [`tt_um_ahan17x_keyer.v`](src/tt_um_ahan17x_keyer.v)) |
| Tests | [`test/`](test/) (cocotb, RTL in lockstep with the golden model), [`tools/test_*.py`](tools/) (pytest), [`formal/`](formal/) |
| A passing GDS and precheck from the Tiny Tapeout flow | the [`gds` workflow](../../actions/workflows/gds.yaml) (badge above); every run's numbers in [docs/AREA.md](docs/AREA.md) |
| Architecture documentation | [docs/info.md](docs/info.md) (datasheet), [docs/SEMANTICS.md](docs/SEMANTICS.md) (the cycle-exact contract), [docs/SERIALIZER.md](docs/SERIALIZER.md) |
| Instruction-set documentation | [docs/isa.md](docs/isa.md) |
| Assembler with example programs | [`tools/keyerasm.py`](tools/keyerasm.py), the programs in [`fw/`](fw/), the host driver [`tools/keyerhost.py`](tools/keyerhost.py) |
| Write-up of the verification approach | [docs/VERIFICATION.md](docs/VERIFICATION.md) and [the section below](#verification-approach) |
| How AI tools were used | [docs/SUBMISSION.md](docs/SUBMISSION.md), section 5 |

## Layout

| Path | What |
|---|---|
| `src/` | Verilog RTL. `tt_um_ahan17x_keyer.v` is the top. `keyer_isa.vh` is generated. |
| `docs/` | Datasheet source (`info.md`), the first hour on the demo board (`DAY_ONE.md`), the ISA reference (`isa.md`), the cycle-exact contract (`SEMANTICS.md`), the serializer guide (`SERIALIZER.md`), the protocol list (`PROTOCOLS.md`), the external facts with their sources and status (`FACTS.md`), decisions and bug ledger. |
| `tools/keyer_isa.py` | Encoding table, the single source of truth for opcodes. |
| `tools/keyerasm.py` | Assembler. `--check-timing` (`tools/keytiming.py`) bounds the slots before every `WAITD` on all paths and compares them with the deadline distance. |
| `tools/keyersim.py`, `tools/keyersim_n.py` | Cycle-exact instruction-set simulator (the golden model): one tile, and the three-tile chip with the front end and the crossbar. |
| `tools/protomodels.py`, `tools/protomodels_*.py` | Protocol models used by the tests: each knows only its protocol (UART, SPI slave and master, I2C slave and master, CAN, JTAG TAP, SW-DP target, PS/2 device, WS2812 decoder, USB low-speed host, 10BASE-T receiver, and others). `tools/judges/` holds the hidden tests of the protocols in `docs/PROTOCOLS.md`. `tools/ser_scenarios.py` holds the serializer scenarios shared by the model and lockstep tests. |
| `tools/mutate.py` | Mutation testing of the RTL (`tools/mutate_equivalents.md` lists the equivalent mutants). |
| `tools/keyerhost.py`, `tools/keyerhost_pc.py` | Host driver: library and command line, on the demo board (MicroPython) and on the simulation; the PC half (transports to the simulation, capture listings and decoders) is `keyerhost_pc.py`. `tools/dayone/` runs the board half under MicroPython against the chip model and checks `docs/DAY_ONE.md` and `docs/info.md`. |
| `tools/test_*.py` | pytest suites for the assembler, ISS and firmware; `test_protomodels.py` checks the USB and Ethernet models against published CRC values, a published Ethernet frame and hand-built USB packets. |
| `fw/` | Firmware, one file per program: `uart.s`, `spi_master.s`, `i2c_master.s`, `capture_demo.s`, `spi_slave.s`, `i2c_slave.s`, `can.s`, `jtag_master.s`, `swd.s`, `ps2_host.s`, `ws2812.s`, on the serializer `usb_ls_device.s`, `eth_10bt_tx.s`, and on tile 0 `eth_10bt_echo.s` and `spi_ser_master.s`; the rest are listed in `docs/PROTOCOLS.md`. Every file takes its timing from `CLK_HZ`, 60 MHz unless set with `-D`. |
| `test/` | cocotb tests, including the ISS-vs-RTL lockstep harness for all three tiles. |
| `synth/` | Yosys area-estimate scripts against the CMOS5L liberty. |
| `formal/` | SymbiYosys proofs (FIFO, pin unit, core, capture and replay, serializer, crossbar), the lineage proofs that relate each tile to the tile of tag `keyer-s0` (`lineage_s1.sh`, `lineage.sby`, `legacy_s0/`), and `equiv_core.sh`, the Yosys equivalence check of the core against a git reference. |
| `fpga/alhambra2/` | Build for the Alhambra II (iCE40 HX4K): wrapper, pins, build and post-synthesis simulation scripts. A synthesis and post-synthesis-simulation result only: it has not been run on a board and no hardware bring-up is planned (D-035). |

## Running the tests

```sh
pip install cocotb pytest
python3 -m pytest tools/ -q          # assembler, ISS, firmware on the ISS
cd test && make                      # cocotb: host interface + lockstep (needs iverilog)
```

Regenerate the Verilog opcode header after editing the ISA table:

```sh
python3 tools/keyer_isa.py --vh > src/keyer_isa.vh
```

## Verification approach

`docs/SEMANTICS.md` defines the behaviour cycle by cycle. The Python model
(`tools/keyersim.py`, `tools/keyersim_n.py`) and the RTL are written from it
independently, by sessions that cannot read each other's side;
`test/keyer_tb.py` then runs the model in lockstep with the RTL from reset,
all three tiles, with every host action (program load, run/stop, FIFO
traffic, pin modes) mirrored from the RTL into the model.
Protocol correctness is checked by independent models that know only the
protocol, not the firmware; the USB and Ethernet models are themselves checked
against published vectors. Constrained-random instruction streams run on both
threads with random pin activity. A static check in the assembler bounds, for
every `WAITD` of every program, the time the program can take to reach it.
Formal proofs cover the FIFO, the pin unit, the core, capture and replay,
the serializer and the crossbar, and relate every tile to the tile of tag
`keyer-s0`; mutation testing measures the suite itself. A QA session ran a
model-against-RTL fuzz farm and a red team against the spec; how each of
its findings was resolved is in docs/VERIFICATION.md.

The layers, what each one found, what each would miss and the commands
that reproduce every number are in [docs/VERIFICATION.md](docs/VERIFICATION.md).
`bash scripts/check_all.sh` runs everything except the mutation campaign,
which is the `mutation` workflow on GitHub (started by hand).

## Status

See `WORKLOG.md` for the running log and `PLAN.md` for the plan. This design is
being built with AI assistance (Claude), with the design decisions reviewed
and owned by the author.

## License

Apache-2.0.
