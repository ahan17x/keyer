# The protocol catalogue on the frozen gate-level netlist

FACTORY_LOG F-012 item 6 and F-019 item 1. Every judge with an
`rtl_case()` (109) was run through the pads only on the gate-level netlist
of the frozen chip, with no delays (zero-delay cell models). The timed
subset with SDF at three corners, and its extension toward all 109, are in
`docs/GL_SDF.md`.

| | |
|---|---|
| Netlist | `tt_submission` of gds run 51012864700: commit 384d9a0, source tree 11695fe, the tree of `rtl-freeze` = `keyer-s5` = ff7279b |
| Run | gl_catalogue 51659529779 on master 7c56fd6, 2026-12-24: 16 shards, one simulator process per judge |
| Harness | `test/test_catalogue_pads.py`: the Keyer-N golden model with its own pin-level host interfaces compared with the netlist's pads every cycle (MISO where the netlist showed 0 or 1); the judge's line models and its own sigrok check on the model's pads, which equal the netlist's on every bit compared; the outboxes read back over SPI at the end |
| Count | **109 run, 109 passed, 0 failed** |
| Negative controls, model side | 2 of 2 failed the comparison as required (a wrong expected pad; the model's MOSI forced during RUN) |
| Negative control, netlist side | the IRQ pad's driver disconnected in the netlist: `ir_rc5` failed at cycle 0 on uo1 (IRQ), as it must |
| The same mode on the RTL | job `rtl` of the same run: passed (uart, lm75, sdcard_spi_m3, each also equal to the RTL lockstep, and the controls) |
| The earlier run | gl_catalogue 51260621552 on fw 954f9e9, 2026-12-23, before red team 15's fixes: also 109 of 109 |
| The RTL catalogue on the frozen tree | protocols 51247394990 (dispatched on fw 62c083c): 109 of 109 passed |

**Checks changed after red team 15 (D-110 items 3 and 4).** QA's red
team 15 (P3 in `docs/QA.md` on branch `qa`) found that the harness
skipped IRQ (uo_out[1]) wherever the netlist showed X or Z, so a floating
IRQ pad passed every judge and both controls (G3); that both controls
change only the model's side (G4); and that the harness kept a 20 ns
clock under `GL_TIMING` (G6). Now:

- IRQ is compared in every cycle like the other pads, and an X or Z there
  is a mismatch. MISO keeps its rule: compared where the netlist shows 0
  or 1, and the host fails on any MISO bit it samples as X. The earlier
  run, 51260621552, ran under the old rule; IRQ was undefined in 0 cycles
  of all 109 of its logs, and the rerun under the new rule gives the same
  count.
- The workflow's job `netlist_control` plants a fault in the gds run's
  netlist (`test/gl_controls.py plant ... irq_float`: the IRQ pad's buffer
  disconnected, QA's plant moved to the netlist) and the `ir_rc5` judge
  must fail at the IRQ pad (`gl_controls.py expect-fail`: a pass, a run
  that did not happen or a failure of another kind fails the job); `count`
  fails unless it succeeded.
- The clock is `keyer_tb.clock()`: 20 ns, or `KEYER_CLK_PS` (16.666 ns)
  under `GL_TIMING`, as in the other suites.

What this does not show: delays (zero-delay models; see `docs/GL_SDF.md`),
the pads and the board (`docs/LATENCY.md`), and anything a judge's case
does not exercise. Simulator wall time is the shard's, on a GitHub runner,
5.0 hours in all.

## By protocol

| Protocol (judge) | Result | Simulator wall time | Shard |
|---|---|---|---|
| ad5626 | pass | 95 s | 11 |
| ad79x0 | pass | 42 s | 04 |
| ade77xx | pass | 99 s | 02 |
| adf435x | pass | 78 s | 06 |
| adns5020 | pass | 78 s | 06 |
| adxl345 | pass | 84 s | 07 |
| am230x | pass | 62 s | 10 |
| amulet_ascii | pass | 237 s | 04 |
| arm_etmv3 | pass | 339 s | 03 |
| arm_itm | pass | 166 s | 02 |
| arm_tpiu | pass | 280 s | 11 |
| atsha204a | pass | 309 s | 13 |
| aud | pass | 74 s | 09 |
| avr_isp | pass | 228 s | 07 |
| avr_pdi | pass | 143 s | 10 |
| caliper | pass | 59 s | 01 |
| cc1101 | pass | 97 s | 15 |
| cec | pass | 299 s | 13 |
| cfp | pass | 140 s | 04 |
| cjtag | pass | 146 s | 08 |
| dali | pass | 98 s | 03 |
| dcf77 | pass | 228 s | 08 |
| dmx512 | pass | 141 s | 09 |
| ds1307 | pass | 166 s | 09 |
| ds2408 | pass | 238 s | 15 |
| ds243x | pass | 249 s | 05 |
| ds28ea00 | pass | 373 s | 09 |
| dsi | pass | 40 s | 08 |
| edid | pass | 248 s | 06 |
| eeprom24xx | pass | 218 s | 12 |
| eeprom93xx | pass | 57 s | 12 |
| em4100 | pass | 112 s | 05 |
| em4305 | pass | 334 s | 04 |
| enc28j60 | pass | 238 s | 13 |
| flexray | pass | 47 s | 13 |
| graycode | pass | 55 s | 05 |
| i2s | pass | 35 s | 11 |
| ir_nec | pass | 220 s | 11 |
| ir_rc5 | pass | 26 s | 01 |
| ir_rc6 | pass | 15.3 min | 00 |
| ir_sirc | pass | 121 s | 08 |
| jtag_ejtag | pass | 112 s | 01 |
| jtag_stm32 | pass | 227 s | 02 |
| lfast | pass | 31 s | 03 |
| lin | pass | 62 s | 15 |
| lm75 | pass | 66 s | 08 |
| ltc242x | pass | 191 s | 15 |
| ltc26x7 | pass | 188 s | 03 |
| maple_bus | pass | 96 s | 13 |
| max72xx | pass | 36 s | 02 |
| mcp230xx | pass | 155 s | 12 |
| mdio | pass | 147 s | 12 |
| microwire | pass | 204 s | 07 |
| midi | pass | 31 s | 06 |
| miller | pass | 157 s | 00 |
| mlx90614 | pass | 253 s | 14 |
| modbus | pass | 344 s | 05 |
| morse | pass | 271 s | 11 |
| mrf24j40 | pass | 88 s | 02 |
| mxc6225xu | pass | 153 s | 10 |
| nes_gamepad | pass | 63 s | 08 |
| nrf24l01 | pass | 201 s | 09 |
| nrf24l01_m3 | pass | 192 s | 10 |
| nrf905 | pass | 53 s | 12 |
| nunchuk | pass | 155 s | 07 |
| onewire_link | pass | 127 s | 07 |
| onewire_network | pass | 180 s | 01 |
| ook | pass | 56 s | 07 |
| ook_oregon | pass | 282 s | 14 |
| pan1321 | pass | 254 s | 09 |
| pca9571 | pass | 185 s | 13 |
| pjdl | pass | 78 s | 09 |
| pjon | pass | 190 s | 06 |
| qi | pass | 87 s | 03 |
| rc_encode | pass | 150 s | 13 |
| rfm12 | pass | 86 s | 04 |
| rgb_led_spi | pass | 254 s | 15 |
| rtc8564 | pass | 165 s | 04 |
| sae_j1850_vpw | pass | 73 s | 10 |
| sbus_futaba | pass | 145 s | 14 |
| sda2506 | pass | 279 s | 15 |
| sdcard_sd | pass | 177 s | 02 |
| sdcard_spi | pass | 168 s | 05 |
| sdcard_spi_m3 | pass | 102 s | 08 |
| sdq | pass | 128 s | 06 |
| seven_segment | pass | 106 s | 12 |
| sipi | pass | 73 s | 00 |
| sle44xx | pass | 348 s | 07 |
| spdif | pass | 96 s | 05 |
| spiflash | pass | 109 s | 00 |
| spiflash_m3 | pass | 249 s | 10 |
| ssi32 | pass | 204 s | 05 |
| st25r39xx_spi | pass | 144 s | 03 |
| st7735 | pass | 120 s | 15 |
| stepper_motor | pass | 81 s | 01 |
| swim | pass | 381 s | 02 |
| t55xx | pass | 227 s | 14 |
| tca6408a | pass | 213 s | 12 |
| tdm_audio | pass | 268 s | 03 |
| tlc5620 | pass | 94 s | 04 |
| uart | pass | 136 s | 11 |
| usb_hid_keyboard | pass | 332 s | 01 |
| usb_packet | pass | 166 s | 06 |
| usb_power_delivery | pass | 285 s | 10 |
| usb_request | pass | 197 s | 11 |
| wiegand | pass | 149 s | 01 |
| x2444m | pass | 94 s | 14 |
| xfp | pass | 140 s | 14 |
| xy2_100 | pass | 48 s | 14 |
