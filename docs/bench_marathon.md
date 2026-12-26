# The bench marathon: every transmit protocol the wiring allows (F-013 a)

Pre-registered on 2026-12-21, before any board run: the list, the rule and the
prediction below are fixed by the commit that adds this file. The run is
`docs/BENCH.md` 8.10, unattended, the night after the bench evening;
results go in section 5 and change none of the rest.

## 1. The rule

- **Which protocols.** Every judge in `tools/judges/` with an `rtl_case()`
  and every pre-catalogue case in `tools/fault_cases/`: 112 in all. A
  protocol is on the list when, on BENCH 8.1's wiring and with no stimulus
  from the bench, the AD3 can record what the judge's own check reads:
  its case needs no model of the other side on the wire, every case pin
  has an AD3 line (the bench set of F-007, and DIO 0 to 2 on uo3, uo4 and
  uo2), the message fits the 16-byte inbox, the run fits a recording, and
  one of the three recording modes below can sample it. The survey that
  sorted them is `tools/bench_marathon.py survey` on the golden model; its
  output is `docs/bench_marathon.json`.

- **Recording.** Record mode at 1 MS/s (WaveForms, 8 s before the start,
  until 3 s after the case's run) when the shortest pulse is at least 3
  samples; else the AD3's buffer of 32 Ki samples, triggered on the first
  fall of uo5 (DIO 6): at 100 MS/s with 5 us before the trigger, or at
  10 MS/s with 100 us before it (two saved workspaces, BENCH 8.6 and 8.10).
  The board's clock is 50 MHz.

- **The board run of one protocol.** As `tools/bench_catalogue.py`: chip
  reset, the firmware on core 0 assembled with `CLK_HZ` 50 MHz, the case's
  message pushed to the inbox, the recording armed, tile 0 started.
- **Pass.** The judge's own `check()` passes on the recording (CaptureRig:
  times from the AD3's samples; the check's clock is the case's). Anything
  else is a fail: an assertion, a capture that did not trigger, a timeout,
  an exception. Each recording is kept (`captures/wf/cat_ID.csv`).
- **The prediction.** For each protocol on the list, the golden model's
  pads at the case's clock, sampled as the AD3 would sample them (its rate,
  its window and its trigger), judged by the same check. A buffered row
  whose shortest pulse is under 3 samples is judged at three sampling
  phases and predicted to pass only if all three pass.

## 2. The list: 60 protocols, 59 predicted to pass

Recording modes: record 44, buffered (100 MS/s) 6, buffered (10 MS/s) 10.
The whole run takes about 26 minutes by the survey's lengths (WaveForms'
start-up and the board's load add to it).

| # | Protocol | Pins (Keyer pin numbers) | Mode | Shortest pulse (us) | Active (us) | Prediction |
|---|---|---|---|---|---|---|
| 1 | `ad5626` | sclk 21, sdin 22, cs 4, ldac 5 | buffered | 2.0 | 167.2 | pass |
| 2 | `adf435x` | clk 21, data 22, le 23 | buffered10 | 2.48 | 493.6 | pass |
| 3 | `am230x` | sda 4 | record | 27.0 | 4922.0 | pass |
| 4 | `arm_etmv3` | swo 21 | record | 8.68 | 1562.4 | pass |
| 5 | `arm_itm` | swo 21 | record | 8.68 | 2343.6 | pass |
| 6 | `arm_tpiu` | swo 21 | record | 8.68 | 1727.3 | pass |
| 7 | `aud` | audck 21, naudsync 22, audata0 4, audata1 5, audata2 6, audata3 7 | buffered | 0.04 | 78.7 | pass |
| 8 | `avr_pdi` | clk 21, data 4 | buffered10 | 2.0 | 542.2 | pass |
| 9 | `caliper` | clk 4, data 5 | record | 6.0 | 282.0 | pass |
| 10 | `cec` | cec 4 | record | 600.0 | 144800.0 | pass |
| 11 | `dali` | dali 4 | record | 416.64 | 13333.2 | pass |
| 12 | `dmx512` | dmx 21 | record | 4.0 | 744.0 | pass |
| 13 | `dsi` | dsi 21 | record | 832.0 | 59904.0 | pass |
| 14 | `em4100` | data 21 | record | 256.0 | 33024.0 | pass |
| 15 | `em4305` | data 21 | record | 4.0 | 22312.0 | pass |
| 16 | `enc28j60` | cs 4, sck 21, mosi 22 | record | 5.0 | 2480.6 | pass |
| 17 | `flexray` | txd 21, txen 22 | buffered | 0.4 | 75.1 | pass |
| 18 | `graycode` | a 21, b 22 | record | 10.0 | 230.0 | pass |
| 19 | `i2s` | sck 21, ws 22, sd 23 | record | 4.0 | 1296.0 | pass |
| 20 | `ir_nec` | led 21 | record | 8.76 | 67983.6 | pass |
| 21 | `ir_rc5` | ir 21 | record | 888.0 | 23976.0 | pass |
| 22 | `ir_rc6` | ir 21, led 22 | record | 9.2 | 22668.5 | pass |
| 23 | `ir_sirc` | ir 21, led 22 | record | 8.32 | 32400.0 | pass |
| 24 | `jtag_ejtag` | tck 21, tms 22, tdi 23, tdo 11 | buffered10 | 2.0 | 519.6 | pass |
| 25 | `jtag_stm32` | tck 21, tms 22, tdi 23, tdo 11 | record | 5.0 | 1428.6 | pass |
| 26 | `lfast` | data 21 | buffered | 0.2 | 16.8 | pass |
| 27 | `lin` | lin 21 | record | 52.08 | 3908.0 | pass |
| 28 | `ltc242x` | cs 4, sck 5, sdo 6 | record | 13.04 | 625.9 | pass |
| 29 | `ltc26x7` | scl 4, sda 5 | record | 5.04 | 756.4 | pass |
| 30 | `max72xx` | clk 21, din 22, load 23 | record | 5.0 | 676.1 | pass |
| 31 | `midi` | midi 21 | record | 32.0 | 1728.0 | pass |
| 32 | `miller` | data 21 | buffered10 | 2.52 | 575.6 | pass |
| 33 | `mlx90614` | scl 4, sda 5 | record | 5.0 | 627.0 | pass |
| 34 | `morse` | key 21 | record | 19997.12 | 1579772.5 | pass |
| 35 | `mrf24j40` | cs 4, sck 21, sdi 22, sdo 11 | buffered10 | 2.0 | 344.9 | pass |
| 36 | `ook` | data 21 | record | 488.0 | 42944.0 | pass |
| 37 | `ook_oregon` | tx 21 | record | 488.28 | 306639.8 | pass |
| 38 | `pjdl` | pjdl 4 | record | 44.0 | 3552.0 | pass |
| 39 | `pjon` | line 4 | record | 44.0 | 7047.9 | pass |
| 40 | `qi` | qi 21 | record | 250.0 | 24500.0 | pass |
| 41 | `rc_encode` | dout 21 | record | 400.0 | 192400.0 | pass |
| 42 | `rgb_led_spi` | sck 21, mosi 22 | record | 5.0 | 715.0 | pass |
| 43 | `sae_j1850_vpw` | data 21 | record | 64.0 | 4872.0 | pass |
| 44 | `sbus_futaba` | sbus 21 | record | 10.0 | 2980.0 | pass |
| 45 | `sda2506` | clk 21, d 4, ce 22 | record | 5.48 | 44760.5 | pass |
| 46 | `sdcard_sd` | clk 21, cmd 4 | buffered10 | 2.0 | 1041.3 | pass |
| 47 | `sdq` | sdq 4 | record | 6.0 | 4206.0 | pass |
| 48 | `seven_segment` | a 21, b 22, c 23, d 4, e 5, f 6, g 7 | buffered10 | 0.12 | 2556.3 | fail: sent 08080001020304050607090a0b0c0d0e sigrok read  '8 0 1 2 3 4 5 6 7 9 - E H L p' wanted       '8 8 0 1 2 3 4 5 6 7 9 - E H L p' |
| 49 | `sipi` | txp 21 | buffered | 0.2 | 24.0 | pass |
| 50 | `ssi32` | sck 21, mosi 22, miso 11, cs 23 | record | 5.0 | 5795.2 | pass |
| 51 | `st7735` | cs 4, clk 21, mosi 22, dc 23 | record | 4.0 | 546.8 | pass |
| 52 | `stepper_motor` | step 21, dir 22 | buffered10 | 2.0 | 402.0 | pass |
| 53 | `t55xx` | data 21 | record | 4.0 | 11324.0 | pass |
| 54 | `tdm_audio` | bclk 21, fsync 22, data 23 | record | 3.88 | 1524.9 | pass |
| 55 | `tlc5620` | clk 21, data 22, load 23, ldac 4 | record | 4.0 | 508.0 | pass |
| 56 | `uart` | tx 18 | record | 8.68 | 583.5 | pass |
| 57 | `wiegand` | d0 4, d1 5 | record | 40.0 | 8040.0 | pass |
| 58 | `x2444m` | ce 21, sk 22, di 23, do 11 | buffered10 | 2.0 | 206.2 | pass |
| 59 | `jtag_master` | tck 19, tms 20, tdi 21, tdo 12 | buffered10 | 1.0 | 110.0 | pass |
| 60 | `spi_master` | sck 19, mosi 20, cs 21, miso 12 | buffered | 0.24 | 17.6 | pass |

## 3. Not on the list (52)

- **The other side is needed on the wire (47).** The case's judge models a
  device that answers (an ACK, MISO, a response frame): `ad79x0`, `ade77xx`, `adxl345`, `amulet_ascii`, `atsha204a`, `avr_isp`, `cc1101`, `cfp`, `cjtag`, `ds1307`, `ds2408`, `ds243x`, `ds28ea00`, `edid`, `eeprom24xx`, `eeprom93xx`, `lm75`, `maple_bus`, `mcp230xx`, `mdio`, `microwire`, `modbus`, `mxc6225xu`, `nes_gamepad`, `nrf24l01`, `nrf905`, `nunchuk`, `onewire_link`, `onewire_network`, `pan1321`, `pca9571`, `rfm12`, `rtc8564`, `sdcard_spi`, `sle44xx`, `spiflash`, `spiflash_m3`, `st25r39xx_spi`, `swim`, `tca6408a`, `usb_hid_keyboard`, `usb_packet`, `usb_power_delivery`, `usb_request`, `xfp`, `swd`, `usb_ls_device`.

- **Too fast for every recording mode, or no uo5 to trigger on (4).** `adns5020` (shortest pulse 2.000 us, active 247 us, uo5 not used (no trigger)); `spdif` (shortest pulse 0.160 us, active 387 us, uo5 not used (no trigger)); `xy2_100` (shortest pulse 2.000 us, active 1122 us, uo5 not used (no trigger)); `ws2812` (shortest pulse 0.400 us, active 59 us, uo5 not used (no trigger)).

- **Longer than a recording (1).** `dcf77` (the case runs 60.4 s; the marathon's recordings are 10 s at most).

## 4. The prediction

**59 of 60 pass.** The one predicted fail, `seven_segment`, is the
trigger's: its first character is on the wire 155 us before uo5's first
fall, outside the 100 us the 10 MS/s buffer keeps, so the recording
starts with the second. Target (F-013 a): 60 or more protocols on real
pins. 60 are on the list; the prediction is 59 passes, one short of 60
passes.

Not predicted, and each would be a fail: a wire the photo of W0 does not
show where 8.1 says; the AD3's trigger position not as 8.6 and 8.10 set
it; the 3.3 V stick input or the buzzer loading uo2 or uo4.

### 4.1 Noted before the filmed run (2026-12-25, 16:30)

The prediction above is unchanged. A practice run of two rows on the
board (`captures/bench_1225/marathon_practice.jsonl`, not part of the
results) failed `aud`: the judge read AUDCK periods of 6 cycles
(120 ns), outside 50..100 ns. The recording
(`captures/wf/cat_aud.csv`, 100 MS/s) has AUDCK's rising edges 100 ns
apart in 3176 of 3227 periods and 90 or 110 ns apart in the rest: the
AD3's clock is not locked to the board's, so an edge falls one 10 ns
sample early or late. The harness turns sample times into whole cycles of
the case's 20 ns clock, so a 110 ns period becomes 6 cycles. The chip's
AUDCK is right; the fail is the harness's rounding, which the model's
prediction (fixed sampling phases) cannot show. The harness is not
changed before the filmed run, so **`aud` is expected to fail there for
this reason**, and its row will say so (FACTORY_LOG FB-046).

### 4.2 Noted before the second filmed run (2026-12-25, 21:50)

The prediction above is unchanged. The first filmed sweep (20:55) ended
at 21:30 with 32 of 60 protocols run, when the laptop hibernated on a
low battery; its results are kept as
`captures/bench_1225/sweep_20261225_205552_film/results_interrupted.jsonl`
and are not part of section 5. In it `aud` failed as 4.1 says, and
`dsi` failed with one complaint: "first start edge at 6757.316 ms after
reset (allowed 5 to 10 ms)". The recording (`cat_dsi.vcd.gz` beside the
results; Record mode, 11 s at 1 MS/s) has the DSI line's 44 edges from
1.257316 s to 1.317315 s, 60.0 ms of activity as the plan lists
(59.904 ms), and no other complaint from the judge. The recording starts
5.5 s before its trigger point, and the harness counts time from the
recording's first sample: 5.5 s + 1.257316 s = 6757.316 ms. A Record-mode
recording carries no mark of the chip's reset, so the judge's
first-frame window cannot be checked this way; the model's prediction
counts from reset and cannot show this. The harness is not changed
before the second filmed run, so **`dsi` is expected to fail there for
this reason**, beside `aud` (FACTORY_LOG FB-051).

### 4.3 After the second filmed run (2026-12-25, 21:49 to 22:30)

The second filmed sweep ran all 60 rows and its table is section 5 as
written that evening: 31 pass, 29 fail. **Rows 34 to 60 (`morse` to
`spi_master`) have no recording and are not results of the chip.**
After row 33 (`mlx90614`, pass, 22:26:54) WaveForms did not close when
the capture script asked it to; each later capture found it running,
printed "WaveForms is running and holds the AD3: quit it first" and
ended in 1 to 8 s without recording, and the sweep wrote each as a fail
(27 rows in 3 minutes; FACTORY_LOG FB-052). Rows 1 to 33 were recorded
and judged: 31 pass; `aud` (4.1) and `dsi` (4.2) fail as noted before
the run. Ahan's decision the same evening: all 60 rows are filmed again in one
take, with the capture scripts closing a WaveForms left open and the
sweep stopping, not failing a row, when a capture does not start. This
take's 60 rows are kept as
`captures/bench_1225/sweep_20261225_214922_film/results_take2.jsonl`;
section 5 is written again from the third take.

### 4.4 Before the third filmed run (2026-12-25, 23:40): how three rows are recorded and read

Ahan's decision (FACTORY_LOG F-026): the fails that come from the bench
harness are fixed before the sweep is filmed again. Nothing in the chip,
the firmware or the judges' checks is changed, and the prediction of
section 4 stays as registered. Three rows are affected.

- **`aud`** (4.1). The fast workspace takes two samples a clock cycle
  (100 MS/s, 50 MHz), so an edge time is a whole or a half cycle. The
  harness rounded exact halves to the even cycle, which read a steady
  5-cycle AUDCK as 6, 4, 6, 4; the take-2 recording has every AUDCK
  period at exactly 100 ns (3227 of 3227). It now reads a recording one
  way throughout (FB-053). Both kept recordings pass, the one of 16:21
  with 90 and 110 ns periods included; on the board 23:36: pass.
- **`dsi`** (4.2). A Record-mode row whose check measures from reset
  gets a reset mark: tile 1 runs `fw/reset_mark.s`, started by the same
  register write as tile 0, and raises uo3 (DIO 0); the harness counts
  time from that edge. On the board 23:37: first start edge 5.833 ms
  after the mark (the firmware's 7 T; the judge allows 5 to 10 ms): pass.
- **`seven_segment`**, predicted **fail** in section 4 because its first
  character is on the wire 155 us before the trigger and the workspace
  keeps 100 us. A buffered row whose `pre_max_us` is beyond what the
  workspace keeps is now recorded with more before the trigger (here
  250 us; `KEYER_WF_PRE_US`, FACTS_PROTOCOLS B4), when its activity
  still fits the buffer. On the board 23:38: pass; in the unfilmed run
  at 23:39 it then read "8 8 0 J1 2 ...": the firmware writes segments
  A, B, C one at a time and D to G together (its own comment), so a
  change of character passes through other patterns for 100 to 200 ns,
  and the 10 MS/s sampler shows one or not by its phase. This is the one
  row the survey lists with pulses shorter than its mode resolves
  (`min_pulse_us` 0.12, under 3 samples). Such a row's lines are now read
  as one bus that takes 3 samples (300 ns) to change; with that, 8 of 8
  runs on the board pass (23:52; 2 of those 8 recordings fail without
  it), and the recording of 23:39 passes. So the registered
  prediction's reason no longer holds, and this row is **expected to
  pass**; `docs/bench_marathon.json` keeps `"prediction": "fail"` and
  adds `"expected": "pass"`. The sweep's verdict compares each row with
  what is expected here.

Expected in the third filmed run: 60 of 60 pass. The 27 rows that had
no recording in the second take were run once, unfilmed, on the board
before it (`captures/bench_1225/marathon_practice.jsonl`).

## 5. Results

Written by `tools/bench_record.py` from `captures/bench/marathon.jsonl` on 2026-12-25 22:30; the list and the prediction above are unchanged. 60 of 60 run: 31 pass, 29 fail; 32 as predicted.

| Protocol | Predicted | Result | When | Why (a fail) |
|---|---|---|---|---|
| `ad5626` | pass | **pass** | 2026-12-25 21:49:23 |  |
| `adf435x` | pass | **pass** | 2026-12-25 21:49:28 |  |
| `am230x` | pass | **pass** | 2026-12-25 21:49:32 |  |
| `arm_etmv3` | pass | **pass** | 2026-12-25 21:50:55 |  |
| `arm_itm` | pass | **pass** | 2026-12-25 21:52:47 |  |
| `arm_tpiu` | pass | **pass** | 2026-12-25 21:54:25 |  |
| `aud` | pass | **fail** | 2026-12-25 21:57:10 | AUDCK period 6 cycles (120.0 ns) at cycle 246, outside 50..100 ns
AUDCK period 6 cycles (120.0 ns) at cycle 256, outside 50..100 ns
AUDCK period 6 cycles (120.0 |
| `avr_pdi` | pass | **pass** | 2026-12-25 21:57:17 |  |
| `caliper` | pass | **pass** | 2026-12-25 21:57:21 |  |
| `cec` | pass | **pass** | 2026-12-25 21:59:01 |  |
| `dali` | pass | **pass** | 2026-12-25 22:00:50 |  |
| `dmx512` | pass | **pass** | 2026-12-25 22:02:35 |  |
| `dsi` | pass | **fail** | 2026-12-25 22:04:14 | ['first start edge at 6586.668 ms after reset (allowed 5 to 10 ms)'] |
| `em4100` | pass | **pass** | 2026-12-25 22:05:52 |  |
| `em4305` | pass | **pass** | 2026-12-25 22:07:33 |  |
| `enc28j60` | pass | **pass** | 2026-12-25 22:09:00 |  |
| `flexray` | pass | **pass** | 2026-12-25 22:10:25 |  |
| `graycode` | pass | **pass** | 2026-12-25 22:10:31 |  |
| `i2s` | pass | **pass** | 2026-12-25 22:11:55 |  |
| `ir_nec` | pass | **pass** | 2026-12-25 22:13:18 |  |
| `ir_rc5` | pass | **pass** | 2026-12-25 22:14:38 |  |
| `ir_rc6` | pass | **pass** | 2026-12-25 22:15:54 |  |
| `ir_sirc` | pass | **pass** | 2026-12-25 22:17:11 |  |
| `jtag_ejtag` | pass | **pass** | 2026-12-25 22:18:24 |  |
| `jtag_master` | pass | **fail** | 2026-12-25 22:30:36 | BenchError: the capture failed (captures/wf/cat_jtag_master.status) |
| `jtag_stm32` | pass | **pass** | 2026-12-25 22:18:30 |  |
| `lfast` | pass | **pass** | 2026-12-25 22:19:44 |  |
| `lin` | pass | **pass** | 2026-12-25 22:19:50 |  |
| `ltc242x` | pass | **pass** | 2026-12-25 22:21:04 |  |
| `ltc26x7` | pass | **pass** | 2026-12-25 22:22:18 |  |
| `max72xx` | pass | **pass** | 2026-12-25 22:23:30 |  |
| `midi` | pass | **pass** | 2026-12-25 22:24:46 |  |
| `miller` | pass | **pass** | 2026-12-25 22:25:59 |  |
| `mlx90614` | pass | **pass** | 2026-12-25 22:26:05 |  |
| `morse` | pass | **fail** | 2026-12-25 22:27:40 | BenchError: the capture failed (captures/wf/cat_morse.status) |
| `mrf24j40` | pass | **fail** | 2026-12-25 22:27:49 | BenchError: the capture failed (captures/wf/cat_mrf24j40.status) |
| `ook` | pass | **fail** | 2026-12-25 22:27:50 | BenchError: the capture failed (captures/wf/cat_ook.status) |
| `ook_oregon` | pass | **fail** | 2026-12-25 22:27:59 | BenchError: the capture failed (captures/wf/cat_ook_oregon.status) |
| `pjdl` | pass | **fail** | 2026-12-25 22:28:08 | BenchError: the capture failed (captures/wf/cat_pjdl.status) |
| `pjon` | pass | **fail** | 2026-12-25 22:28:16 | BenchError: the capture failed (captures/wf/cat_pjon.status) |
| `qi` | pass | **fail** | 2026-12-25 22:28:25 | BenchError: the capture failed (captures/wf/cat_qi.status) |
| `rc_encode` | pass | **fail** | 2026-12-25 22:28:34 | BenchError: the capture failed (captures/wf/cat_rc_encode.status) |
| `rgb_led_spi` | pass | **fail** | 2026-12-25 22:28:43 | BenchError: the capture failed (captures/wf/cat_rgb_led_spi.status) |
| `sae_j1850_vpw` | pass | **fail** | 2026-12-25 22:28:52 | BenchError: the capture failed (captures/wf/cat_sae_j1850_vpw.status) |
| `sbus_futaba` | pass | **fail** | 2026-12-25 22:29:01 | BenchError: the capture failed (captures/wf/cat_sbus_futaba.status) |
| `sda2506` | pass | **fail** | 2026-12-25 22:29:09 | BenchError: the capture failed (captures/wf/cat_sda2506.status) |
| `sdcard_sd` | pass | **fail** | 2026-12-25 22:29:18 | BenchError: the capture failed (captures/wf/cat_sdcard_sd.status) |
| `sdq` | pass | **fail** | 2026-12-25 22:29:20 | BenchError: the capture failed (captures/wf/cat_sdq.status) |
| `seven_segment` | fail | **fail** | 2026-12-25 22:29:28 | BenchError: the capture failed (captures/wf/cat_seven_segment.status) |
| `sipi` | pass | **fail** | 2026-12-25 22:29:30 | BenchError: the capture failed (captures/wf/cat_sipi.status) |
| `spi_master` | pass | **fail** | 2026-12-25 22:30:37 | BenchError: the capture failed (captures/wf/cat_spi_master.status) |
| `ssi32` | pass | **fail** | 2026-12-25 22:29:31 | BenchError: the capture failed (captures/wf/cat_ssi32.status) |
| `st7735` | pass | **fail** | 2026-12-25 22:29:40 | BenchError: the capture failed (captures/wf/cat_st7735.status) |
| `stepper_motor` | pass | **fail** | 2026-12-25 22:29:49 | BenchError: the capture failed (captures/wf/cat_stepper_motor.status) |
| `t55xx` | pass | **fail** | 2026-12-25 22:29:50 | BenchError: the capture failed (captures/wf/cat_t55xx.status) |
| `tdm_audio` | pass | **fail** | 2026-12-25 22:29:59 | BenchError: the capture failed (captures/wf/cat_tdm_audio.status) |
| `tlc5620` | pass | **fail** | 2026-12-25 22:30:08 | BenchError: the capture failed (captures/wf/cat_tlc5620.status) |
| `uart` | pass | **fail** | 2026-12-25 22:30:17 | BenchError: the capture failed (captures/wf/cat_uart.status) |
| `wiegand` | pass | **fail** | 2026-12-25 22:30:26 | BenchError: the capture failed (captures/wf/cat_wiegand.status) |
| `x2444m` | pass | **fail** | 2026-12-25 22:30:35 | BenchError: the capture failed (captures/wf/cat_x2444m.status) |
