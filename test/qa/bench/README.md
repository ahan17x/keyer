# Damaged bench recordings (Q-010)

What the bench checks of branch `fw` (0caa98c) say about recordings that
are wrong. Findings: docs/QA.md, "F12 to F19 and F23 to F25 as first found".

- `dmglib.py`: reads a WaveForms CSV as edges (compared with
  tools/ad3_capture.py's reader on a 100 MS/s and a 1 MS/s file: equal) and
  damages it. `video1.py`: video 1's checks as tools/evening.py runs them.
  `sweep.py`: the 60 rows as tools/bench_marathon.py judges them.
  `against_model.py`: every line of the filmed sweep against the golden
  model. `rates_cannot_fail.py`: F16.
- `round1.tsv`: every damage of round 1 and whether its check passed it.

Every check was first run on the undamaged recording: all pass. Not judged
here: what comes from the board and not the recording (tile 2's capture,
the outboxes, the song's flags), which the real run also needs.

## Round 1

| Damage (sweep, 60 rows) | Tried | Still pass | Of which |
|---|---|---|---|
| a line stuck at 0 or 1 | 374 | 20 | 7 on lines the chip drives (F18), 13 on inputs nothing drives on the bench (TDO, MISO) |
| a line carrying another's signal, or two swapped | 373 | 28 | the same lines |
| one bit inverted, by the line's shortest level | 938 | 163 | see below |
| one bit inverted across one clock edge | 1509 | 240 | see below |
| time x0.5 or x2 | 120 | 51 | F19 |
| time x0.9 or x1.1 | 120 | 70 | 37 rows |
| time x0.98 or x1.02 | 120 | 108 | not counted as a miss: a receiver has to take it |
| cut short, then nothing | 240 | 39 | aud, avr_pdi, em4305, i2s, t55xx, tdm_audio at every length (18): their clock or carrier runs on after the data; 21 lose only the last 1 % |
| another row's recording | 180 | 0 | |

An inverted bit that passes is not always a miss: a data line that changes
where its clock does not sample carries the same data. Round 2 sorts them.

Half speed passes on 28 rows: ad5626, adf435x, avr_pdi, caliper, enc28j60,
graycode, jtag_ejtag, jtag_master, jtag_stm32, lfast, ltc242x, ltc26x7,
max72xx, mlx90614, mrf24j40, ook, ook_oregon, rgb_led_spi, sda2506,
sdcard_sd, seven_segment, sipi, spi_master, ssi32, st7735, tdm_audio,
tlc5620, x2444m. Double speed too, but for ltc26x7, mlx90614, st7735,
tdm_audio and tlc5620.

Per row: `round1.tsv`.

## Round 2

- **The 403 inverted bits that passed** (`sweep_decoded.py`, output
  `round2_decoded.txt`): for 373 every text sigrok prints is the same as on
  the undamaged recording, so the bit carries nothing there. For 30 sigrok
  reads something else and the row passes: `jtag_master` 7 (one of them F25,
  the others extra or missing idle states), `jtag_ejtag` 3 and `jtag_stm32` 1
  (idle states), `x2444m` 8 (SPI bytes read differently; the x2444m
  decoder's own lines, which the check reads, are the same), `ad5626` 2,
  `spi_master` 2, `ssi32` 2, `mrf24j40` 1 (chip select splits or joins a
  transfer), `ltc26x7` 2 (an ACK slot reads ACK with no device), `ltc242x` 1
  (first status bit), `seven_segment` 1 (one digit more).
- **The chip's own capture** in 8.5 (`chip_capture.py`): F12.
- **Old files**: `stale_sweep.py` (F23), `stale_vcd_8_8.py` (8.8 reads the
  VCD of an earlier run when the conversion fails).
- **One row, one file**: `judge_row.py`.
- **The filmed lines against the golden model** (`against_model.py`, output
  `against_model.txt`): 59 of the 60 rows compared, 55 equal to the model
  edge for edge within the sample time. The other four: `dsi` and `ook` run 0.16 % and 0.06 %
  long (their 250 kHz clock on the board), `ir_rc5` starts from a shorter
  idle, and `avr_pdi`'s 13 rising data edges are each 0.9 us late while its
  13 falling ones are on time, which fits an open-drain line with a pull-up.
  `morse` was not compared (1.8 s of model time).

## Round 3: what a real bench does wrong

`round3.py`, 1,435 damages of the 60 filmed recordings, all controls pass:
360 still pass (`round3.tsv`). 220 of those are a line late by half its
shortest level, a rise late by 0.4 of it, or a short glitch, which a receiver
that samples once a bit is right to accept. Of the other 140, sigrok reads the
same texts for 128 (`round3_decoded.txt`): lost or frozen samples inside an
idle line or a running carrier (`em4305`, `t55xx`, `avr_pdi`), chip select,
LDAC or LED lines late by 2 levels, and 13 lines upside down, 8 of them clocks
(`jtag_master`, `ltc242x`, `mrf24j40`, `rgb_led_spi`, `sdcard_sd`, `spi_master`,
`tlc5620`, `x2444m`). So a pass does not show the clock's idle level or which
edge the data changes on; `ir_rc5`, `em4305` and `t55xx` pass with the data
line inverted, and `ad5626`'s LDAC and `stepper_motor`'s step line are not
checked for polarity. The filmed recordings themselves are right:
`against_model.txt`. No sweep row passes with its first 30 % missing.

## Round 4: the same on video 1

`video1_round4.py`, output `round4.txt`; all controls pass. The wire check
(`lines`) passes 78 of 80: it asks only that a line moves, so this is F14
again. Without it 69 of 271 pass. 8.5-lin and 8.5-midi pass with the flipped
copy upside down (F12). The rest: lines the check does not read (DIO 6 in
8.5), lines late by a fraction of a level or by two, slow rises, short
glitches, samples lost while a line is idle. 8.11 passes with DIO 1 or DIO 2
upside down. 8.8 and 8.5-song refuse every lost, frozen, late or repeated
stretch.
