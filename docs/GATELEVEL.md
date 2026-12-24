# The protocol catalogue on the frozen gate-level netlist

FACTORY_LOG F-012 item 6 and F-019 item 1. Every judge with an
`rtl_case()` (109) was run through the pads only on the gate-level netlist
of the frozen chip, with no delays (zero-delay cell models). The timed
subset, with SDF at three corners, is pre-registered in `docs/GL_SDF.md`;
its 36 cases (12 drawn judges x 3 corners) passed, 36 of 36 (gl_sdf
51424814245, `docs/GL_SDF.md` section 8).

| | |
|---|---|
| Netlist | `tt_submission` of gds run 51012864700: commit 384d9a0, source tree 11695fe, the tree of `rtl-freeze` = `keyer-s5` = ff7279b |
| Run | gl_catalogue 51260621552 on fw 954f9e9, 2026-12-23: 16 shards, one simulator process per judge |
| Harness | `test/test_catalogue_pads.py`: the Keyer-N golden model with its own pin-level host interfaces compared with the netlist's pads every cycle; the judge's line models on the pads; the judge's own sigrok check; the outboxes read back over SPI at the end |
| Count | **109 run, 109 passed, 0 failed** |
| Negative controls | 2 of 2 failed the comparison as required (a wrong expected pad; the model's MOSI forced during RUN) |
| The same mode on the RTL | job `rtl` of the same run: passed (uart, lm75, sdcard_spi_m3, each also equal to the RTL lockstep, and the controls) |
| The RTL catalogue on the frozen tree | protocols 51247394990 (dispatched on fw 62c083c): 109 of 109 passed |

What this does not show: delays (zero-delay models; the drawn subset with
delays is in `docs/GL_SDF.md`),
the pads and the board (`docs/LATENCY.md`), and anything a judge's case
does not exercise. Simulator wall time is the shard's, on a GitHub runner,
4.9 hours in all.

## By protocol

| Protocol (judge) | Result | Simulator wall time | Shard |
|---|---|---|---|
| ad5626 | pass | 66 s | 11 |
| ad79x0 | pass | 45 s | 04 |
| ade77xx | pass | 76 s | 02 |
| adf435x | pass | 77 s | 06 |
| adns5020 | pass | 70 s | 06 |
| adxl345 | pass | 86 s | 07 |
| am230x | pass | 38 s | 10 |
| amulet_ascii | pass | 333 s | 04 |
| arm_etmv3 | pass | 209 s | 03 |
| arm_itm | pass | 136 s | 02 |
| arm_tpiu | pass | 210 s | 11 |
| atsha204a | pass | 213 s | 13 |
| aud | pass | 41 s | 09 |
| avr_isp | pass | 246 s | 07 |
| avr_pdi | pass | 91 s | 10 |
| caliper | pass | 73 s | 01 |
| cc1101 | pass | 101 s | 15 |
| cec | pass | 200 s | 13 |
| cfp | pass | 248 s | 04 |
| cjtag | pass | 240 s | 08 |
| dali | pass | 58 s | 03 |
| dcf77 | pass | 356 s | 08 |
| dmx512 | pass | 79 s | 09 |
| ds1307 | pass | 91 s | 09 |
| ds2408 | pass | 247 s | 15 |
| ds243x | pass | 236 s | 05 |
| ds28ea00 | pass | 217 s | 09 |
| dsi | pass | 63 s | 08 |
| edid | pass | 248 s | 06 |
| eeprom24xx | pass | 320 s | 12 |
| eeprom93xx | pass | 84 s | 12 |
| em4100 | pass | 111 s | 05 |
| em4305 | pass | 11.7 min | 04 |
| enc28j60 | pass | 160 s | 13 |
| flexray | pass | 31 s | 13 |
| graycode | pass | 55 s | 05 |
| i2s | pass | 26 s | 11 |
| ir_nec | pass | 161 s | 11 |
| ir_rc5 | pass | 32 s | 01 |
| ir_rc6 | pass | 14.6 min | 00 |
| ir_sirc | pass | 208 s | 08 |
| jtag_ejtag | pass | 134 s | 01 |
| jtag_stm32 | pass | 171 s | 02 |
| lfast | pass | 18 s | 03 |
| lin | pass | 65 s | 15 |
| lm75 | pass | 117 s | 08 |
| ltc242x | pass | 197 s | 15 |
| ltc26x7 | pass | 115 s | 03 |
| maple_bus | pass | 65 s | 13 |
| max72xx | pass | 27 s | 02 |
| mcp230xx | pass | 223 s | 12 |
| mdio | pass | 211 s | 12 |
| microwire | pass | 213 s | 07 |
| midi | pass | 30 s | 06 |
| miller | pass | 160 s | 00 |
| mlx90614 | pass | 286 s | 14 |
| modbus | pass | 343 s | 05 |
| morse | pass | 204 s | 11 |
| mrf24j40 | pass | 69 s | 02 |
| mxc6225xu | pass | 96 s | 10 |
| nes_gamepad | pass | 90 s | 08 |
| nrf24l01 | pass | 111 s | 09 |
| nrf24l01_m3 | pass | 116 s | 10 |
| nrf905 | pass | 76 s | 12 |
| nunchuk | pass | 156 s | 07 |
| onewire_link | pass | 131 s | 07 |
| onewire_network | pass | 218 s | 01 |
| ook | pass | 57 s | 07 |
| ook_oregon | pass | 281 s | 14 |
| pan1321 | pass | 147 s | 09 |
| pca9571 | pass | 122 s | 13 |
| pjdl | pass | 43 s | 09 |
| pjon | pass | 188 s | 06 |
| qi | pass | 54 s | 03 |
| rc_encode | pass | 100 s | 13 |
| rfm12 | pass | 103 s | 04 |
| rgb_led_spi | pass | 268 s | 15 |
| rtc8564 | pass | 249 s | 04 |
| sae_j1850_vpw | pass | 46 s | 10 |
| sbus_futaba | pass | 129 s | 14 |
| sda2506 | pass | 280 s | 15 |
| sdcard_sd | pass | 135 s | 02 |
| sdcard_spi | pass | 166 s | 05 |
| sdcard_spi_m3 | pass | 172 s | 08 |
| sdq | pass | 126 s | 06 |
| seven_segment | pass | 148 s | 12 |
| sipi | pass | 67 s | 00 |
| sle44xx | pass | 369 s | 07 |
| spdif | pass | 90 s | 05 |
| spiflash | pass | 100 s | 00 |
| spiflash_m3 | pass | 148 s | 10 |
| ssi32 | pass | 179 s | 05 |
| st25r39xx_spi | pass | 88 s | 03 |
| st7735 | pass | 146 s | 15 |
| stepper_motor | pass | 97 s | 01 |
| swim | pass | 294 s | 02 |
| t55xx | pass | 242 s | 14 |
| tca6408a | pass | 304 s | 12 |
| tdm_audio | pass | 162 s | 03 |
| tlc5620 | pass | 138 s | 04 |
| uart | pass | 99 s | 11 |
| usb_hid_keyboard | pass | 400 s | 01 |
| usb_packet | pass | 164 s | 06 |
| usb_power_delivery | pass | 175 s | 10 |
| usb_request | pass | 147 s | 11 |
| wiegand | pass | 185 s | 01 |
| x2444m | pass | 93 s | 14 |
| xfp | pass | 161 s | 14 |
| xy2_100 | pass | 54 s | 14 |
