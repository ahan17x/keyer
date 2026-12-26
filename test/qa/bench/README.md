# Damaged bench recordings (Q-010)

What the bench checks of branch `fw` (0caa98c) say about recordings that
are wrong. Findings: docs/QA.md, "Fix before filming" (F12 to F19).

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
where its clock does not sample carries the same data. The rows where a
flip matters and passes are for round 2.

Half speed passes on 28 rows: ad5626, adf435x, avr_pdi, caliper, enc28j60,
graycode, jtag_ejtag, jtag_master, jtag_stm32, lfast, ltc242x, ltc26x7,
max72xx, mlx90614, mrf24j40, ook, ook_oregon, rgb_led_spi, sda2506,
sdcard_sd, seven_segment, sipi, spi_master, ssi32, st7735, tdm_audio,
tlc5620, x2444m. Double speed too, but for ltc26x7, mlx90614, st7735,
tdm_audio and tlc5620.

Per row: `round1.tsv`.
