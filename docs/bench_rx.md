# The receive sweep: the AD3's pattern generator as the sender (BENCH 8.15)

Written by `tools/bench_rx.py page` from `docs/bench_rx.json` (the plan, made on the golden model before the board ran) and the results each sweep wrote (`captures/bench_1225/rx/`). Method, limits and the two harness faults: `docs/BENCH.md` 8.15.

## Result

- 2026-12-27 01:41, the first run: **19 of 21 pass**, 2 fail (`captures/bench_1225/rx/sweep1_0141/`).
- 2026-12-27 02:02, after the harness's two faults were fixed (FACTORY_LOG FB-066): **21 of 21 pass**, 0 fail (`captures/bench_1225/rx/sweep2_0202/`).

A row passes if the outbox bytes read from the board are the golden model's and the row's own check (its judge's hidden-test check, sigrok's decoder where the row has one) passes on the AD3's 1 MS/s recording of all sixteen lines. The pattern is fixed: the sender does not react to Keyer.

| # | Row | Firmware | Played on (pad, AD3 line) | Samples x step | Keyer drives | Outbox on the board | 01:41 | 02:02 |
|---|---|---|---|---|---|---|---|---|
| 1 | `ad79x0` | `fw/ad79x0.s` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull) | 2046 x 1400 ns | uo5 | (none) | **pass** | **pass** |
| 2 | `ade77xx` | `fw/ade77xx.s` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull), ui5 (DIO 15, push-pull) | 2046 x 650 ns | uo5 | 7F 93 04 0D 7E 9C A5 5A 01 | **pass** | **pass** |
| 3 | `adxl345` | `fw/adxl345.s` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull), ui5 (DIO 15, push-pull) | 1980 x 200 ns | uo5 | 2D 08 80 00 F2 00 00 00 00 00 00 | **pass** | **pass** |
| 4 | `amulet_ascii` | `fw/amulet_ascii.s` | ui3 (DIO 13, push-pull) | 1980 x 260 ns | uo5 | E7 31 32 48 69 00 | **pass** | **pass** |
| 5 | `avr_isp` | `fw/avr_isp.s` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull), ui5 (DIO 15, push-pull) | 2035 x 760 ns | uo5 | (none) | **pass** | **pass** |
| 6 | `ds1307` | `fw/ds1307.s` | uio4 (DIO 9, open drain), uio5 (DIO 10, open drain) | 2010 x 510 ns | uio5 | 00 | **pass** | **pass** |
| 7 | `ds2408` | `fw/ds2408.s` | uio4 (DIO 9, open drain) | 2048 x 4120 ns | uio4 | (none) | **fail**: the check on the recording: ds2408: 5 annotations, 5 expected; first difference at 4: got 'PIO sample: 0x8f', expected 'PIO sample: 0x0f' onewire_network: 7 annotations, 7 expected; first difference at 6: got 'Data: 0x8f', expected 'Data: 0x0f' | **pass** |
| 8 | `lm75` | `fw/lm75.s` | uio4 (DIO 9, open drain), uio5 (DIO 10, open drain) | 1997 x 360 ns | uio5 | (none) | **pass** | **pass** |
| 9 | `modbus` | `fw/modbus.s` | ui3 (DIO 13, push-pull) | 2042 x 2230 ns | uo5 | (none) | **pass** | **pass** |
| 10 | `mxc6225xu` | `fw/mxc6225xu.s` | uio4 (DIO 9, open drain), ui3 (DIO 13, push-pull) | 2022 x 430 ns | uio4 | 2D | **pass** | **pass** |
| 11 | `nes_gamepad` | `fw/nes_gamepad.s` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull) | 1994 x 240 ns | uo5 | 7F B5 EE EE | **pass** | **pass** |
| 12 | `onewire_link` | `fw/onewire_link.s` | uio4 (DIO 9, open drain) | 2039 x 1950 ns | uio4 | BE | **pass** | **pass** |
| 13 | `pan1321` | `fw/pan1321.s` | ui3 (DIO 13, push-pull) | 2043 x 1560 ns | uo5 | 52 4F 4B 0D 0A 4F 4B 0D 0A | **pass** | **pass** |
| 14 | `pca9571` | `fw/pca9571.s` | uio4 (DIO 9, open drain), uio5 (DIO 10, open drain) | 2016 x 500 ns | uio5 | A5 3C 5A | **pass** | **pass** |
| 15 | `rtc8564` | `fw/rtc8564.s` | uio4 (DIO 9, open drain), uio5 (DIO 10, open drain) | 2018 x 530 ns; from the second sweep, 9 changes one sample later (FB-066) | uio5 | 02 45 03 59 04 23 | **fail**: the check on the recording: i2c row: 30 texts, expected 30; first difference at 16: sigrok ['NACK', 'Data write: 03', 'NACK'], expected ['ACK', 'Data write: 03', 'ACK'] | **pass** |
| 16 | `sle44xx` | `fw/sle44xx.s` | uio4 (DIO 9, open drain), ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull) | 2027 x 930 ns | uio4 | 30 FC 00 | **pass** | **pass** |
| 17 | `xfp` | `fw/xfp.s` | uio4 (DIO 9, open drain), uio5 (DIO 10, open drain) | 2014 x 330 ns | uio5 | (none) | **pass** | **pass** |
| 18 | `spi_slave_mode0` | `fw/spi_slave.s` `-D SPI_MODE=0` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull), ui5 (DIO 15, push-pull) | 2025 x 340 ns | uio0 | 9F 01 03 A5 5A 12 34 | **pass** | **pass** |
| 19 | `spi_slave_mode1` | `fw/spi_slave.s` `-D SPI_MODE=1` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull), ui5 (DIO 15, push-pull) | 2025 x 340 ns | uio0 | 9F 01 03 A5 5A 12 34 | **pass** | **pass** |
| 20 | `spi_slave_mode2` | `fw/spi_slave.s` `-D SPI_MODE=2` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull), ui5 (DIO 15, push-pull) | 2025 x 340 ns | uio0 | 9F 01 03 A5 5A 12 34 | **pass** | **pass** |
| 21 | `spi_slave_mode3` | `fw/spi_slave.s` `-D SPI_MODE=3` | ui3 (DIO 13, push-pull), ui4 (DIO 14, push-pull), ui5 (DIO 15, push-pull) | 2025 x 340 ns | uio0 | 9F 01 03 A5 5A 12 34 | **pass** | **pass** |

"Keyer drives": the uio pads Keyer drove at any time in the model's run and the uo pads the row names; the check reads them on the recording.

What the four SPI rows tell apart (on the model, `spi_cross`): the mode 1 row passes only with the target built for mode 1 and the mode 3 row only with the build for mode 3. The mode 0 row also passes with the build for mode 3, and the mode 2 row with the build for mode 1: those pairs read and change their data on the same clock edges and differ only in the clock's level between frames, which such a master and target work through. So the mode 0 and mode 2 rows show a target that works with a mode 0 and a mode 2 master, not which of the two builds was loaded.

## Rows not played, and why

30 of the 51 rows with a model on the wire are not played. The AD3 plays a fixed pattern of at most 2048 samples that does not react to Keyer; each reason is the survey's, on the golden model.

| Row | Why not |
|---|---|
| `atsha204a` | replayed 50000 ns late, +0 ppm: outbox ['E0', '88', '39', '3A', 'E0', 'F8', '18', '18'], the judge's run ['04', '11', '33', '43', '07', '00', '00', '00'] (the sender waits for Keyer, or the samples are too coarse) |
| `cc1101` | replayed 50000 ns late, +0 ppm: outbox ['00', '10', 'F0', 'F0', '0F', '00', 'B1', '00'], the judge's run ['0F', '0F', '0F', '0F', '00', 'B1', '00', '14'] (the sender waits for Keyer, or the samples are too coarse) |
| `cfp` | the check does not pass on the judge's own run sampled at 1 MS/s: mdio Decode row: sent ['ADDR: 8000 READ: 000E PRTAD: 05 DEVAD: 01', 'ADDR: 8001 READ: 0042 PRTAD: 05 DEVAD: 01'] read ['ADDR: 8000 READ: 001D PRTAD: 05 D |
| `cjtag` | replayed 50000 ns late, +0 ppm: outbox ['B4', 'E0', '87'], the judge's run ['75', 'BA', 'AE'] (the sender waits for Keyer, or the samples are too coarse) |
| `ds243x` | the check does not pass on the judge's own run sampled at 1 MS/s: [Ann(start=516000.0, end=1482000.0, pd='onewire_network-1', row='text', text="ROM command: 0xaa 'unrecognized'"), Ann(start=1492000.0, end=2050000.0, pd='onewir |
| `ds28ea00` | replayed 50000 ns late, +0 ppm: the check fails: |
| `edid` | changes closer than the 5800 ns sample step for more than one sample |
| `eeprom24xx` | replayed 50000 ns late, +0 ppm: outbox ['F2', 'BA'], the judge's run ['4B', '45'] (the sender waits for Keyer, or the samples are too coarse) |
| `eeprom93xx` | the check does not pass on the judge's own run sampled at 1 MS/s: [Ann(start=287000.0, end=347000.0, pd='eeprom93xx-1', row='Warnings', text='Not enough word bits')] |
| `maple_bus` | the check does not pass on the judge's own run sampled at 1 MS/s: [Ann(start=20000.0, end=25000.0, pd='maple_bus-1', row='Fields', text='Frame error'), Ann(start=40000.0, end=52000.0, pd='maple_bus-1', row='Fields', text='Fram |
| `mcp230xx` | replayed 50000 ns late, +0 ppm: outbox ['01', '01'], the judge's run ['00', '00', '0A', 'C0'] (the sender waits for Keyer, or the samples are too coarse) |
| `mdio` | the check does not pass on the judge's own run sampled at 1 MS/s: [Ann(start=804000.0, end=1060000.0, pd='mdio-1', row='Decode', text='READ: 86B5 PHYAD: 21 REGAD: 02 ERROR'), Ann(start=988000.0, end=996000.0, pd='mdio-1', row |
| `microwire` | replayed 50000 ns late, +0 ppm: outbox ['0F', 'FF', 'FF'], the judge's run ['4B', '65', '79'] (the sender waits for Keyer, or the samples are too coarse) |
| `nrf24l01` | replayed 50000 ns late, +0 ppm: the check fails: annotation 1: sigrok read ('Responses', 'Reg STATUS = "00"'), expected ('Responses', 'Reg STATUS = "0E"') (before it: [('Commands', 'Cmd W_REGISTER: CONFIG = "0 |
| `nrf905` | replayed 50000 ns late, +0 ppm: outbox ['05', '01', 'C8'], the judge's run ['A0', '39', '05'] (the sender waits for Keyer, or the samples are too coarse) |
| `nunchuk` | replayed 50000 ns late, +0 ppm: the check fails: 8 transactions (STOP, then a bus-free gap), 2 expected |
| `onewire_network` | replayed 50000 ns late, +0 ppm: outbox ['FF'], the judge's run ['0A'] (the sender waits for Keyer, or the samples are too coarse) |
| `rfm12` | replayed 50000 ns late, +0 ppm: outbox [], the judge's run ['05'] (the sender waits for Keyer, or the samples are too coarse) |
| `sdcard_spi` | replayed 50000 ns late, +0 ppm: outbox ['0F', '0F', '10'], the judge's run ['00', '00', '05'] (the sender waits for Keyer, or the samples are too coarse) |
| `spiflash` | replayed 50000 ns late, +0 ppm: outbox ['00', '04', '66', 'A7', '26', 'A7'], the judge's run ['4B', '65', '79', '65', '72', '21'] (the sender waits for Keyer, or the samples are too coarse) |
| `spiflash_m3` | replayed 50000 ns late, +0 ppm: outbox ['00', '04', 'B6', '57', '96', '57'], the judge's run ['4B', '65', '79', '65', '72', '21'] (the sender waits for Keyer, or the samples are too coarse) |
| `st25r39xx_spi` | replayed 50000 ns late, +0 ppm: outbox ['00', '00', '0A', '00'], the judge's run ['EA', 'A5', '5A', '0D'] (the sender waits for Keyer, or the samples are too coarse) |
| `swim` | changes closer than the 3150 ns sample step for more than one sample |
| `tca6408a` | replayed 50000 ns late, +0 ppm: outbox ['F2'], the judge's run ['56'] (the sender waits for Keyer, or the samples are too coarse) |
| `usb_hid_keyboard` | changes closer than the 690 ns sample step for more than one sample |
| `usb_packet` | the check does not pass on the judge's own run sampled at 1 MS/s: ["the function's packet at cycle 1650 (None): bit time 594.6 ns, more than 1.5% from 666.7", "the function's packet at cycle 1650 (None): transitions 1000 ns ap |
| `usb_power_delivery` | replayed 50000 ns late, +0 ppm: outbox [], the judge's run ['00'] (the sender waits for Keyer, or the samples are too coarse) |
| `usb_request` | the check does not pass on the judge's own run sampled at 1 MS/s: [Ann(start=33000.0, end=38325.0, pd='usb_packet-1', row='Packet fields', text='SYNC ERROR: 00111011'), Ann(start=33000.0, end=56421.0, pd='usb_packet-1', row='P |
| `swd` | the check does not pass on the judge's own run sampled at 1 MS/s (the wire changes every 20 ns, the recording samples every 1000 ns): the check read nothing from it |
| `usb_ls_device` | the check does not pass on the judge's own run sampled at 1 MS/s: [('usb_signalling-1', 'Bits', 'Bit stuff error')] |

The survey replays each pattern on the golden model at 5 settings of (lateness ns, rate ppm): (50000, +0), (50007, +0), (50013, +0), (1e+06, +100), (1.00001e+06, -100); a released uio line rises uio4 1700 ns, uio5 100 ns late (measured on this bench, board idle: uio4 has the FPGA's pull-up only, uio5 the 1.51 kohm of 8.12).
