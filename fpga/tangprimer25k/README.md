# Keyer on the Tang Primer 25K

A build of the unmodified chip for the Sipeed Tang Primer 25K on its Dock
(GW5A-LV25MG121, 50 MHz oscillator; docs/FACTS.md M1 to M4), with the open
Gowin flow: Yosys, nextpnr-himbaechel and Project Apicula's `gowin_pack`,
loaded with openFPGALoader (FACTS M5, M6, M9). It is the board for the
demo (DECISIONS D-057): the melody, the OLED, the LEDs and the captures of
`docs/BENCH.md`.

The sources are the ASIC's `src/` files with `KEYER_IMEM_FLOPS` defined,
which selects the behavioural program memory. `keyer_tangprimer25k.v` is
the board wrapper. It holds the pins, a power-on reset, a heartbeat and
`keyer_uart_spi_bridge.v`. The bridge lets `tools/keyerhost.py` drive the
chip's SPI host interface over the Dock's USB serial port, where the
Tiny Tapeout demo board would use its RP2350. No chip RTL is changed. The
core runs on the 50 MHz crystal. The ASIC is hardened at 60 MHz
(DECISIONS D-066), and every firmware and host tool defaults to 60 MHz, so
on this board build the firmware for 50 MHz and tell the tools: `load
fw/X.s -D CLK_HZ=50000000`, `bench.py --clock 50e6`, `melody.py` and
`song.py --clock 50e6`, `can_host.py --clk 50000000`. (Until D-066 the
ASIC was signed off at 50 MHz and the two clocks were the same.)

Status, 2026-12-11: builds, and passes the simulations below. The board
arrived on 2026-12-13; the single-tile chip of that date ran on it on
2026-12-14 and 2026-12-15 (`docs/BENCH.md` sections 2 and 4). The
three-tile build (`NCORES=3`) ran on it from 2026-12-24 to 2026-12-27
(BENCH section 8).

## Build and load

```sh
bash fpga/tangprimer25k/build.sh                                    # synthesis, place and route, bitstream, summary
openFPGALoader -b tangprimer25k fpga/tangprimer25k/build/keyer.fs    # load into the FPGA (lost at power-off)
openFPGALoader -b tangprimer25k -f fpga/tangprimer25k/build/keyer.fs # write the flash (kept)
bash fpga/tangprimer25k/sim.sh                                      # the pads-only tests on the post-synthesis netlist
make -C fpga/tangprimer25k -f Makefile.bridge                       # the bridge and wrapper, RTL, at 115200 baud
MHZ=60 NCORES=3 bash fpga/tangprimer25k/build.sh                    # the core at 60 MHz from the PLL: build/keyer_60.fs
make -C fpga/tangprimer25k -f Makefile.bridge PLL60=1               # the bridge simulation of the 60 MHz build
```

`MHZ=60` (2026-12-26) builds `keyer_tangprimer25k_pll60.v`: the same
wrapper behind the GW5A's PLLA, 50 MHz x 24 / 20 = 60 MHz (VCO 1200 MHz),
held in reset until the PLL's lock, the bridge at 521 clocks a bit (115163
baud). Its intermediates are in `build/60/`; the default build and
`build/keyer.fs` are not touched. Firmware for it is built for the chip's
60 MHz (no `-D CLK_HZ=50000000`). The heartbeat on J5-12 shows which clock
a bitstream has: 1.788 Hz at 60 MHz, 1.490 Hz at 50 MHz. The PLL's formula
and VCO range are Apicula 0.36's, not checked against Gowin's documents
(unverified). On the board, 2026-12-27 02:12 (docs/BENCH.md 8.13): the
bridge answers at 60 MHz, and `fw/eth_10bt_tx.s` sends one frame whose bit
time on TX+ is 100.0125 ns by the AD3's clock, so the core's clock is
59.9925 MHz by that clock (-125 ppm; the AD3's own error is not known).
Built with
`NCORES=3`, seed 1: 77.4 MHz achieved against 60 required on the PLL's
output, the only clock nextpnr reports; 14,140 LUT4, 3,791 DFF, 15 block
RAMs, 1 PLLA of 6. Bridge simulation with `PLL60=1 CPB=25` (the bridge at
30 clocks of 60 MHz): 3 of 3, the reset held until lock included; at the
bitstream's bit time (434 against 521) only the first test was run, and
passed (the second, estimated at 40 minutes there, was stopped).

Tools: `brew install yosys nextpnr openfpgaloader`, and `pip install
apycula` into the repo's `.venv` (docs/SETUP.md section 7). `FREQ=` and
`SEED=` change the constraint and the placement seed. `blinky/` is a
two-LED test of the flow and the board on its own (`bash
fpga/tangprimer25k/blinky/build.sh`).

## Result

Build of 2026-12-11. Tools: Yosys 0.71, nextpnr-himbaechel 0.11.1,
Apycula 0.36. Options: `-nolutram -noalu`, `--vopt sspi_as_gpio`, seed 1.

| Item | Value |
|---|---|
| Synthesis | 3,918 LUT, 1,412 flip-flops, no ALU cells (`-noalu`) |
| Placed | 4,782 LUT4 of 23,040 (21%), 1,412 DFF of 23,040, 19 I/O |
| Block RAM | 5 of 56: the program memory (SPX9) and the four FIFOs (DPX9B) |
| Clock | 80.4 MHz achieved against 50 MHz required (nextpnr) |
| Post-synthesis simulation | 13 of 13 host-interface and pads-only tests pass; the 10 lockstep tests skip, as at gate level (`sim.sh`) |
| Keyer-N, N = 2 (2026-12-15, D-062) | 7,771 LUT and 2,513 flip-flops in synthesis; placed 9,297 LUT4 of 23,040 (40%), 2,513 DFF; block RAM 10 of 56 (two program memories, eight FIFOs); 63.9 MHz achieved against 50 required; post-synthesis simulation 13 of 13 (10 lockstep tests skip), 10 block RAMs in the netlist; bridge simulation 2 of 2 |
| Bridge simulation (RTL) | 2 of 2: identify and flags; reset plus the driver's self-tests through the bridge at 434 clocks a bit (`Makefile.bridge`) |

Notes on the build:

- **No distributed RAM.** The GW5A on this board has none (FACTS M4), so
  `-nolutram` is used, as in Apicula's own recipe.
- **FIFOs in block RAM.** Left alone, Yosys would put the 16-entry FIFOs in
  flip-flops. `build.sh` sets `ram_style "block"` on them in the synthesis
  script; the RTL is not edited.
- **`-noalu`, in both the bitstream and the simulation.** With Yosys 0.69,
  the netlist built with Gowin ALU cells failed a register read-back test
  and the one built with `-noalu` passed. With 0.71 both pass. The cause
  was not found, and 0.69 is no longer installed (BUGS 74). The option
  costs some LUTs and leaves a lot of clock margin.
- **`--sspi_as_gpio --cpu_as_gpio`.** J6 pins 7 and 9 (H8, G7) are also
  configuration pins. These flags release them as I/O, as Apicula's board
  recipe does (FACTS M5).

`sim.sh` synthesises the Tiny Tapeout top with the same options, without
the wrapper, and runs the tests that the ASIC's gate-level job runs.
Yosys's Gowin library describes the block RAMs with ports only (FACTS M8).
Simulated as is, every memory read was undriven and 10 of 13 tests failed
(BUGS 73). `sim_spx9.v` and `sim_dpx9b.v`, written by
`gen_bram_models.py`, model them from the contract Yosys maps memories
onto. So the simulation checks the logic around the RAMs against what
Yosys assumed, not against Gowin's silicon. The silicon is checked on the
board: `keyerhost.py selftest` writes and reads back all 256 program words
and echoes 40 bytes through the FIFOs.

## The host bridge

`keyer_uart_spi_bridge.v` speaks 8N1 at 115200 baud (434 clocks a bit at
50 MHz; FACTS M7). The protocol is in the file's header comment:

- `'X' len_lo len_hi cmd data…` makes one SPI transaction and answers `'x'`
  plus one MISO byte per data byte.
- `'R'` resets the chip with CS_n held high and answers `'r'`.
- `'I'` answers `K B version flags`.

On the PC, `tools/keyerhost.py` runs every command over it:

```sh
python3 tools/keyerhost.py --serial /dev/cu.usbserial-XXXX1 selftest
python3 tools/keyerhost.py --serial /dev/cu.usbserial-XXXX1 load fw/uart.s
```

To find the port, run `ls /dev/cu.usb*` before and after plugging in
the Dock. If more than one appears, use the one where `id` answers
(`docs/BENCH.md`). Install pyserial first: `pip install pyserial`.

Python can also use it directly: `KeyerHost(SerialTransport(port))`. The
cocotb test `test_bridge.py` puts `BridgeTransport` in front of a
simulated UART; `tools/test_keyerhost.py` checks the framing against a
Python model of the protocol.

## Pins

Firmware pin numbers are the chip's (docs/isa.md: uio 0-7, ui 8-15, uo
16-23). Each PMOD has +3V3 on pins 1 and 2 and GND on pins 3 and 4 (FACTS
M1).

| Dock pin | FPGA ball | Signal | Firmware pin |
|---|---|---|---|
| J4-5 .. J4-12 | C11 C10 B11 B10 D11 D10 G11 G10 | `uio[0]` .. `uio[7]`, bidirectional, weak pull-ups | 0 .. 7 |
| J5-5 .. J5-10 | L5 K5 K11 L11 E11 E10 | `uo[2]` .. `uo[7]` | 18 .. 23 |
| J5-11 | A11 | IRQ (`uo[1]`) | 17 |
| J5-12 | A10 | heartbeat, about 1.5 Hz | none |
| J6-5 .. J6-9 | H5 J5 H8 H7 G7 | `ui[3]` .. `ui[7]`, weak pull-downs | 11 .. 15 |
| J6-10 | G8 | bridge busy (a debug output) | none |
| S1 | H11 | reset of the chip and the bridge while pressed | none |
| S2 | H10 | `ui[7]`, ORed with J6-9 | 15 |
| debugger UART | B3 (RX), C3 (TX) | the bridge | none |

`ui[0..2]` and `uo[0]` (the host SPI) go to the bridge, not to pins.
