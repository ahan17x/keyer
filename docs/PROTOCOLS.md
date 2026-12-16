# Protocols: one row each

Kept current by the firmware session (docs/FACTORY.md). Status: `pass`, `fail`
(with the reason), `writing`, `judging`, or blank (not started). "Judge"
is the hidden test (`tools/judges/`); "runs" is the number of simulator
processes the blind writer started (scripts/factory_sandbox.sh); "hand-ins"
counts the writer's hand-ins; "tag" is the hardware the result holds on.
Words are of 256, at 60 / 50 MHz. "Reason" is set for a fail, one of
`memory`, `rate`, `crc`, `coding`, `pins`, `judge`, `other` (F-004 in
docs/FACTORY_LOG.md; the tally is at the top of docs/FACTORY.md). "Clock"
is the `CLK_HZ` the judge ran the firmware at in simulation: 60 MHz, or
lower for a very slow protocol, whose wire timing is still the real one
(F-005). Every protocol also assembles at 60 and 50 MHz.

## Before this catalogue (not counted in it)

| Protocol | Firmware | Judge | Tag |
|---|---|---|---|
| UART 8N1 | fw/uart.s | tools/judges/test_judge_uart.py (the reference judge) | keyer-s0 |
| SPI master, SPI slave | fw/spi_master.s, fw/spi_slave.s | tools/test_fw.py, test_fw_spi_slave.py | keyer-s0 |
| I2C controller, I2C target | fw/i2c_master.s, fw/i2c_slave.s | tools/test_fw.py, test_fw_i2c_slave.py | keyer-s0 |
| CAN 2.0A | fw/can.s | tools/test_fw_can.py | keyer-s0 |
| JTAG, SWD | fw/jtag_master.s, fw/swd.s | tools/test_fw_jtag_master.py, test_fw_swd.py | keyer-s0 |
| PS/2 host | fw/ps2_host.s | tools/test_fw_ps2_host.py | keyer-s0 |
| WS2812 | fw/ws2812.s | tools/test_fw_ws2812.py | keyer-s0 |
| USB low-speed device | fw/usb_ls_device.s | tools/test_fw_usb_ls_device.py | keyer-s0 |
| 10BASE-T transmit | fw/eth_10bt_tx.s | tools/test_fw_eth_10bt_tx.py | keyer-s0 (60 MHz only) |

## Tier 1: the pool (heldout.md section 1.1), in the order of the draw

The order is filled in from docs/catalogue.md section 5 once drand round
34880212 is published; until then the rows are in pool order.

| Order | No. | Decoder | Status | Reason | Judge | Clock | Words | Rate | Runs | Hand-ins | Tag |
|---|---|---|---|---|---|---|---|---|---|---|---|
|  | 1 | `am230x` |  |  |  |  |  |  |  |  |  |
|  | 2 | `aud` |  |  |  |  |  |  |  |  |  |
|  | 3 | `avr_pdi` |  |  |  |  |  |  |  |  |  |
|  | 4 | `caliper` |  |  |  |  |  |  |  |  |  |
|  | 5 | `cec` |  |  |  |  |  |  |  |  |  |
|  | 6 | `cjtag` |  |  |  |  |  |  |  |  |  |
|  | 7 | `dali` |  |  |  |  |  |  |  |  |  |
|  | 8 | `dcf77` |  |  |  |  |  |  |  |  |  |
|  | 9 | `dsi` |  |  |  |  |  |  |  |  |  |
|  | 10 | `em4100` |  |  |  |  |  |  |  |  |  |
|  | 11 | `em4305` |  |  |  |  |  |  |  |  |  |
|  | 12 | `flexray` |  |  |  |  |  |  |  |  |  |
|  | 13 | `graycode` |  |  |  |  |  |  |  |  |  |
|  | 14 | `i2s` |  |  |  |  |  |  |  |  |  |
|  | 15 | `ir_nec` |  |  |  |  |  |  |  |  |  |
|  | 16 | `ir_rc5` |  |  |  |  |  |  |  |  |  |
|  | 17 | `ir_rc6` |  |  |  |  |  |  |  |  |  |
|  | 18 | `ir_sirc` |  |  |  |  |  |  |  |  |  |
|  | 19 | `lfast` |  |  |  |  |  |  |  |  |  |
|  | 20 | `maple_bus` |  |  |  |  |  |  |  |  |  |
|  | 21 | `mdio` |  |  |  |  |  |  |  |  |  |
|  | 22 | `microwire` |  |  |  |  |  |  |  |  |  |
|  | 23 | `miller` |  |  |  |  |  |  |  |  |  |
|  | 24 | `morse` |  |  |  |  |  |  |  |  |  |
|  | 25 | `onewire_link` |  |  |  |  |  |  |  |  |  |
|  | 26 | `ook` |  |  |  |  |  |  |  |  |  |
|  | 27 | `pjdl` |  |  |  |  |  |  |  |  |  |
|  | 28 | `qi` |  |  |  |  |  |  |  |  |  |
|  | 29 | `rc_encode` |  |  |  |  |  |  |  |  |  |
|  | 30 | `sae_j1850_vpw` |  |  |  |  |  |  |  |  |  |
|  | 31 | `sda2506` |  |  |  |  |  |  |  |  |  |
|  | 32 | `sdcard_sd` |  |  |  |  |  |  |  |  |  |
|  | 33 | `sdq` |  |  |  |  |  |  |  |  |  |
|  | 34 | `seven_segment` |  |  |  |  |  |  |  |  |  |
|  | 35 | `sle44xx` |  |  |  |  |  |  |  |  |  |
|  | 36 | `spdif` |  |  |  |  |  |  |  |  |  |
|  | 37 | `st7735` |  |  |  |  |  |  |  |  |  |
|  | 38 | `stepper_motor` |  |  |  |  |  |  |  |  |  |
|  | 39 | `swim` |  |  |  |  |  |  |  |  |  |
|  | 40 | `t55xx` |  |  |  |  |  |  |  |  |  |
|  | 41 | `tdm_audio` |  |  |  |  |  |  |  |  |  |
|  | 42 | `tlc5620` |  |  |  |  |  |  |  |  |  |
|  | 43 | `usb_power_delivery` |  |  |  |  |  |  |  |  |  |
|  | 44 | `wiegand` |  |  |  |  |  |  |  |  |  |
|  | 45 | `xy2-100` |  |  |  |  |  |  |  |  |  |

## Tier 2: sigrok's stacked decoders (counted separately)

Not started.

## Tier 3: protocols outside sigrok, judged by an independent model

Not started.
