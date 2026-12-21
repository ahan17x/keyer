# Outside cores, Part A (docs/outside_cores.md)

Keyer's three-tile RTL (`tt_um_ahan17x_keyer`, NCORES 3, MEM512 1 as in
`src/config.json`) and one outside core in one Verilog top per pair, both
clocked at 50 MHz, in Icarus Verilog through cocotb. Keyer is driven through
its host interface with `tools/keyerhost.py` (`KeyerHost` over
`SimTransport`); each pair's firmware from `fw/` runs on tile 0, assembled
with `CLK_HZ = 50000000`. Each core is driven through its own interface as
its documentation describes (AXI stream, Wishbone registers, the 16550 and
the SJA1000 register maps). Twenty transfers in each direction a pair
allows, all data (and lengths, addresses, IDs) from `random.Random(20261221)`;
the pass rule is section 2's.

The cores are read from `~/.cache/keyer-outside/` (`OUTSIDE=` overrides),
where `scripts/outside_cores.sh` fetches each at its pinned commit. Nothing of
theirs is copied here and none of their scripts or Makefiles is run.

## Commands

```sh
bash scripts/outside_cores.sh          # once: fetch the cores, check every pin
cd test/outside
make all                               # every pair, one after the other (26 min on 2026-12-21)
make list                              # the pair names
make PAIR=8_uart_af                    # one pair
```

| # | Pair | Command | Keyer firmware | Wall time of the test (2026-12-21) |
|---|---|---|---|---|
| 1 | alexforencich `i2c_master` | `make PAIR=1_i2cm_af` | `fw/i2c_slave.s` | 274 s |
| 2 | alexforencich `i2c_slave` | `make PAIR=2_i2cs_af` | `fw/i2c_master.s` | 208 s |
| 3 | OpenCores I2C `i2c_master_top` | `make PAIR=3_i2cm_oc` | `fw/i2c_slave.s` | 321 s |
| 4 | OpenCores `i2cSlave` (Fielding) | `make PAIR=4_i2cs_fielding` | `fw/i2c_master.s` | 246 s |
| 5 | nandland `SPI_Master_With_Single_CS` | `make PAIR=5_spim_nandland` | `fw/spi_slave.s` | 10 s |
| 6 | nandland `SPI_Slave` | `make PAIR=6a_spis_nandland` and `make PAIR=6b_spis_nandland_ser` | `fw/spi_master.s` (6a), `fw/spi_ser_master.s` (6b) | 13 s, 12 s |
| 7 | OpenCores SPI `spi_top` | `make PAIR=7_spim_oc` | `fw/spi_slave.s` | 10 s |
| 8 | alexforencich `uart` | `make PAIR=8_uart_af` | `fw/uart.s` | 80 s |
| 9 | OpenCores 16550 `uart_top` | `make PAIR=9_uart_16550` | `fw/uart.s` | 85 s |
| 10 | OpenCores CAN `can_top` | `make PAIR=10_can_oc` | `fw/can.s` | 267 s |

`make PAIR=... WAVES=1` also writes `sim_build/<pair>/top_<pair>.fst`. Each
run writes `results_<pair>.xml` (cocotb) and `results/<pair>.json` (the
directions and transfers that passed, the error if any, notes, simulated and
wall time).

## Files

- `Makefile`: Keyer's sources (a copy of `test/Makefile`'s list), each
  pair's core files, defines and include paths (only those the core
  offers: `CAN_WISHBONE_IF` and the CAN core's `bench/verilog` for its
  `timescale.v`; the 16550's pinned copy has only the 8-bit bus, so no
  define). The core's files come first on the command line, so that the
  `default_nettype none` of Keyer's files does not reach a core that
  declares nets by assignment (alexforencich's `i2c_slave.v`).
- `top_<pair>.v`: Keyer, the core and the wires. An open-drain line (I2C
  SCL and SDA, the CAN bus) is the AND of every side's drive, released to 1;
  Keyer's drive is 0 when its uio output enable is set and its output is 0.
  A tri-stated SPI MISO into a Keyer input is pulled up (`tri1`).
- `outside.py`: start (clock, Keyer reset, MCID check, host), the seeded
  generator, assembling, a Wishbone master, a valid/ready handshake, the
  result record. `i2c_target.py` (pairs 1 and 3), `i2c_controller.py`
  (pairs 2 and 4) and `spis_nandland.py` (pair 6) hold the shared
  transfers; `test_<pair>.py` the rest.
- `spi_timing.v` (pairs 5 and 7): measures the SPI timing the master gives
  `fw/spi_slave.s` against its header's limits; recorded, not a pass rule.

## Harness choices a reader should know

- The core is held in reset until Keyer's firmware is running: Keyer's
  push-pull outputs drive 0 after reset (fw/uart.s's header), so a UART
  core would otherwise see a break on its RX before Keyer's TX idles high.
- SPI rates: pairs 5 and 7 run SCK at clk / 20 (2.5 MHz), the fastest
  `fw/spi_slave.s` allows; pair 6 runs Keyer's master at 1 MHz (section 3's
  "250 kHz to 1 MHz"; `KEYER_SPI_HZ` overrides it).
- CAN: BTR0 0x04, BTR1 0x2F: 20 tq of 10 clocks, sample point 85% (Keyer's
  88%). The arbitration is set up by queuing both frames while a third
  frame (from the core) is on the bus.
