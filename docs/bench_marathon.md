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
  Since 2026-12-26 a pass also needs every line the chip drives to be
  as the golden model's, edge for edge (section 4.7). The four filmed
  takes were run before that rule; 4.7 has each take judged again.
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
at 21:30 with 33 of 60 protocols run (31 pass; this section first said
32: corrected 2026-12-26, QA F20), when the laptop hibernated on a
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

**What is kept of the board runs quoted above** (added 2026-12-26, QA
F22; until then only this section had them), in
`captures/bench_1225/fix_4_4_20261225/`:

- `fixcheck.jsonl` and `fixcheck.log`: the three rows run one after the
  other, `aud`, `dsi` and `seven_segment`, each pass. Their rows are
  dated 23:34:52, 23:35:06 and 23:36:36; the times above (23:36, 23:37,
  23:38) were written from memory and are about two minutes late.
- `cat_dsi_mark_2337.vcd.gz`: that `dsi` recording with the reset mark
  on DIO 0 (first start edge 5.833 ms after the mark).
- `seven.jsonl`, `seven_1.log` to `seven_8.log` and `seven_run1.vcd.gz`
  to `seven_run8.vcd.gz`: the 8 runs of 23:52 to 23:54. Judged again on
  2026-12-26: 8 of 8 pass as the sweep reads them; without the bus rule
  runs 5 and 8 fail.
- `seven_2339_unfilmed.vcd.gz`: the recording that read "8 8 0 J1 2";
  it fails without the bus rule and passes with it.
- Not kept: `aud`'s recording of 23:34 (the third take's recording of
  the same name replaced it) and the first `seven_segment` recording of
  23:36; their rows are in `fixcheck.jsonl`.

### 4.5 After the third filmed run (2026-12-25 23:59 to 2026-12-26 01:05)

All 60 rows ran in one take, each with a recording: **59 pass, 1 fail**.
The fail is `flexray`, and it is the harness's (FACTORY_LOG FB-054), from
the change of 4.4: a longer lead before the trigger was given to every
buffered row with an edge before its workspace's window, and `flexray`
has one, 7.6 us before the trigger, where the firmware raises the line
to idle. Its recording started 50 us before the trigger instead of 5, so
it begins with the line low from power-up, and the receiver model read
that as the start of a frame. The filmed recording itself
(`cat_flexray`, 00:17:19), read from 5 us before the trigger as in the
first two takes, passes the same check. The rule now names its rows
(`seven_segment` only). The filmed result stays as it was recorded: 59
of 60. `aud`, `dsi` and `seven_segment` passed.

### 4.6 Before the fourth filmed run (2026-12-26, 10:40)

Take 3's rows are kept as
`captures/bench_1225/sweep_20261225_235917_film/results_take3.jsonl`;
section 5 below is take 3's table until the fourth take rewrites it.
With FB-054's fix, the 16 buffered rows and `dsi` were run on the board
(unfilmed, 10:30): 17 of 17 pass, `flexray` among them; the rows
are `captures/bench_1225/pre_take4_20261226_1030.jsonl`, the output the
`.log` beside it. Expected in the
fourth filmed run: 60 of 60 pass.

### 4.7 After the filming (2026-12-26): every driven line against the golden model

QA put damaged copies of the filmed recordings through the checks
(docs/QA.md on branch `qa`, F18, F19 and F25) and they passed: a chip
output stuck or swapped where sigrok's decoder reads the same bytes
(`flexray`'s TxEN, `ad5626`'s LDAC, four chip selects), the whole
recording at half or double speed (28 rows), and `jtag_master`'s data
scan sent to the instruction register. A row's check read what sigrok
printed, and sigrok does not look at every line or at the clock.

**The rule added** (`bench_catalogue.as_model`; FACTORY_LOG F-027,
FB-055, FB-058). After the row's own check, every line the chip drives
(the uo pins, and a uio pin that moves on the model) is compared with
the golden model's run of the same firmware and inbox:

1. **The same edges in the same order on each line, and none left
   out.** Every edge of the recording inside the comparison is compared
   with one of the model's. Of the model's, only an edge within the
   tolerance of an end of the recording may be absent.
2. **Each edge in its place:** within 2 samples plus 0.5 % of its
   distance from the edge the recording and the model are set against
   each other at. The 0.5 % is for the clock, not the chip: a slow row's
   model runs at the judge's lower clock, where the firmware's delays
   round differently than at the board's 50 MHz (`dsi` reads 0.12 % long
   over 80 ms, `ir_rc5` 0.07 %).
3. **Each gap in its place:** the gap from one edge to the next on a
   line, and from each edge to the next on whichever line that is, is
   the model's within 2 samples plus 0.5 % of the gap. So one edge out
   of place, one pulse gone, or one line a clock period early against
   the others is found wherever it is.
4. **A line with no edge has the model's level.**
5. **A released line's rise may be late** by 0.4 of that line's shortest
   level, 2 us at most: a uio pad that the model leaves high without
   driving it rises through its pull-up (`avr_pdi`'s data line reads
   0.86 us late on every rise and on no fall). A line the chip drives
   both ways has no such allowance.
6. **The ends.** Before a line's first compared edge the recording has
   as many edges as the model, start-up writes included, so its first
   pulse cannot be left out, by damage or by setting the recording one
   clock period late. After its last compared edge, every edge of the
   model that falls clear of the recording's end by the tolerance is in
   the recording, and no other: a line cannot stop early.
7. **How much is compared.** A buffer recording (0.33 or 3.3 ms) is
   compared over its whole length: the model runs on past the case's
   end. A Record-mode recording is compared over the case's own run;
   where the chip goes on sending after it (`i2s`, `tdm_audio`, `t55xx`
   and `em4305`: a clock or a carrier that does not stop), the model is
   run on to the recording's end, some 200 million cycles, and all of it
   is compared. Each row's result carries the edges compared, the
   model's edges, and the recording's edges outside the comparison.
8. A row whose pulses are shorter than the recording resolves
   (`seven_segment`) has both sides read by the bus rule of 4.4.

Not compared: the input pins and uio pins that never move on the model
(nothing drives them on the bench), the model's first 64 cycles (the
start-up writes, counted by rule 6 and not timed), and `sle44xx`'s
two-tile run (its own check reads both sides).

**The first version of this rule left edges out** (FB-058; found by the
hardware session on 2026-12-26 with 548 damaged copies of the fourth
take's recordings: each moving line stuck low and high, two lines
swapped, one pulse removed, one edge moved by half its gap). It drew
the comparison in until its ends stood clear of the model's edges,
which on a line whose edges are closer than the tolerance left up to 64
edges at each end uncompared (`i2s` 36 of 361 compared, `caliper` 7 of
55), and it had rules 2, 4 and 5 only, with rule 5 on every line. It
caught 498 of the 548; 20 passed the row's whole check. Rules 1, 3, 6
and 7 and the limit on rule 5 are the fix.

**The second version let a line stop early at the end of a long
recording** (FB-059; found by the hardware session the same day with a
second set of 2,135 damaged copies, at seeded places along each
recording). An edge of the model near the recording's end was allowed
to be absent by the widest tolerance, 0.5 % of its distance from the
edge the two are set at: 20 ms at the end of a 4 s comparison, where
`em4305`'s carrier could stop 5,000 edges early and pass. Rule 6's
second half is the fix: an edge at the end is placed by the compared
edge nearest to it.

**What it resolves, measured on the fourth take's 60 recordings.**

- As recorded, 60 of 60 pass. 4,691,476 edges are compared of the
  4,691,488 the model has inside the recordings (the 12, three on each of the four long rows, are at
  the recordings' ends and are counted by rule 6); 61 edges of the
  recordings lie outside the comparison (the start-up writes, counted
  by rule 6). Four rows are compared over some 4.3 s of chip time each:
  `t55xx` 1,359,465 edges, `tdm_audio` 1,108,783, `i2s` 1,103,261,
  `em4305` 1,100,038.
- With the recording's times scaled, all 60 fail at x0.5, x2, x0.9,
  x1.1, x0.98 and x1.02.
- The hardware session's 548 damaged copies: all 548 fail, by this
  comparison alone. Of its second set of 2,135, 2,126 fail and 9 pass:
  5 are an edge inside the first 64 cycles 60 to 192 ns out of place
  (`spi_master` 3, `lfast` 2: those edges are counted and not timed),
  and 4 are a rise of `sdcard_sd`'s released CMD line 1.2 us late,
  inside rule 5's allowance.
- A line that stops early or starts late (its last or first 2, 4, 10,
  100, 1,000 or 5,000 edges gone, on every line of every row):
  708 of 708 fail.
- QA's damaged recordings fail: `flexray` with TxEN stuck low or TXD
  and TxEN swapped; `ad5626` with LDAC stuck low, stuck high, or
  carrying the clock; `spi_master`, `mrf24j40`, `ssi32` and `st7735`
  with the chip select stuck low; `jtag_master` with the scan in the
  other register.

**What it does not show.** A speed error under 0.5 % (the board's
oscillator is not measured here); a released line's rise up to 2 us
late; the timing of an edge inside the model's first 64 cycles (so
"every edge in its place" is said of the edges after them); an edge
within 2 samples of a recording's end; anything on an input; and a
fault the model shares with the chip, which is the lockstep's job and
not the bench's.

**The filmed takes judged again** with this rule, from their kept
recordings and without the board (`tools/bench_marathon.py rejudge`,
`tools/bench_rejudge.py`): the table is in `docs/bench_1225.md`, "The
filmed runs, judged again".

## 5. Results

Written by `tools/bench_record.py` from `captures/bench/marathon.jsonl` on 2026-12-26 11:57; the list and the prediction above are unchanged. 60 of 60 run: 60 pass, 0 fail; 59 as predicted.

| Protocol | Predicted | Result | When | Why (a fail) |
|---|---|---|---|---|
| `ad5626` | pass | **pass** | 2026-12-26 10:50:23 |  |
| `adf435x` | pass | **pass** | 2026-12-26 10:50:37 |  |
| `am230x` | pass | **pass** | 2026-12-26 10:50:50 |  |
| `arm_etmv3` | pass | **pass** | 2026-12-26 10:52:19 |  |
| `arm_itm` | pass | **pass** | 2026-12-26 10:53:43 |  |
| `arm_tpiu` | pass | **pass** | 2026-12-26 10:55:05 |  |
| `aud` | pass | **pass** | 2026-12-26 10:56:38 |  |
| `avr_pdi` | pass | **pass** | 2026-12-26 10:56:53 |  |
| `caliper` | pass | **pass** | 2026-12-26 10:57:05 |  |
| `cec` | pass | **pass** | 2026-12-26 10:58:36 |  |
| `dali` | pass | **pass** | 2026-12-26 11:00:06 |  |
| `dmx512` | pass | **pass** | 2026-12-26 11:01:37 |  |
| `dsi` | pass | **pass** | 2026-12-26 11:03:05 |  |
| `em4100` | pass | **pass** | 2026-12-26 11:04:25 |  |
| `em4305` | pass | **pass** | 2026-12-26 11:05:52 |  |
| `enc28j60` | pass | **pass** | 2026-12-26 11:07:18 |  |
| `flexray` | pass | **pass** | 2026-12-26 11:08:41 |  |
| `graycode` | pass | **pass** | 2026-12-26 11:08:56 |  |
| `i2s` | pass | **pass** | 2026-12-26 11:10:21 |  |
| `ir_nec` | pass | **pass** | 2026-12-26 11:11:44 |  |
| `ir_rc5` | pass | **pass** | 2026-12-26 11:13:12 |  |
| `ir_rc6` | pass | **pass** | 2026-12-26 11:14:39 |  |
| `ir_sirc` | pass | **pass** | 2026-12-26 11:16:03 |  |
| `jtag_ejtag` | pass | **pass** | 2026-12-26 11:17:27 |  |
| `jtag_master` | pass | **pass** | 2026-12-26 11:56:43 |  |
| `jtag_stm32` | pass | **pass** | 2026-12-26 11:17:41 |  |
| `lfast` | pass | **pass** | 2026-12-26 11:19:04 |  |
| `lin` | pass | **pass** | 2026-12-26 11:19:18 |  |
| `ltc242x` | pass | **pass** | 2026-12-26 11:20:44 |  |
| `ltc26x7` | pass | **pass** | 2026-12-26 11:22:11 |  |
| `max72xx` | pass | **pass** | 2026-12-26 11:23:37 |  |
| `midi` | pass | **pass** | 2026-12-26 11:25:01 |  |
| `miller` | pass | **pass** | 2026-12-26 11:26:23 |  |
| `mlx90614` | pass | **pass** | 2026-12-26 11:26:37 |  |
| `morse` | pass | **pass** | 2026-12-26 11:28:06 |  |
| `mrf24j40` | pass | **pass** | 2026-12-26 11:29:33 |  |
| `ook` | pass | **pass** | 2026-12-26 11:29:47 |  |
| `ook_oregon` | pass | **pass** | 2026-12-26 11:31:17 |  |
| `pjdl` | pass | **pass** | 2026-12-26 11:32:43 |  |
| `pjon` | pass | **pass** | 2026-12-26 11:34:06 |  |
| `qi` | pass | **pass** | 2026-12-26 11:35:28 |  |
| `rc_encode` | pass | **pass** | 2026-12-26 11:36:51 |  |
| `rgb_led_spi` | pass | **pass** | 2026-12-26 11:38:21 |  |
| `sae_j1850_vpw` | pass | **pass** | 2026-12-26 11:39:50 |  |
| `sbus_futaba` | pass | **pass** | 2026-12-26 11:41:13 |  |
| `sda2506` | pass | **pass** | 2026-12-26 11:42:40 |  |
| `sdcard_sd` | pass | **pass** | 2026-12-26 11:44:05 |  |
| `sdq` | pass | **pass** | 2026-12-26 11:44:19 |  |
| `seven_segment` | fail; pass after 4.4 | **pass** | 2026-12-26 11:45:46 |  |
| `sipi` | pass | **pass** | 2026-12-26 11:46:01 |  |
| `spi_master` | pass | **pass** | 2026-12-26 11:56:55 |  |
| `ssi32` | pass | **pass** | 2026-12-26 11:46:13 |  |
| `st7735` | pass | **pass** | 2026-12-26 11:47:38 |  |
| `stepper_motor` | pass | **pass** | 2026-12-26 11:49:01 |  |
| `t55xx` | pass | **pass** | 2026-12-26 11:49:15 |  |
| `tdm_audio` | pass | **pass** | 2026-12-26 11:50:41 |  |
| `tlc5620` | pass | **pass** | 2026-12-26 11:52:09 |  |
| `uart` | pass | **pass** | 2026-12-26 11:53:33 |  |
| `wiegand` | pass | **pass** | 2026-12-26 11:54:56 |  |
| `x2444m` | pass | **pass** | 2026-12-26 11:56:28 |  |
