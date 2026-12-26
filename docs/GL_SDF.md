# The catalogue with SDF timing at three corners: a pre-registered subset

FACTORY_LOG F-019 item 1. This page fixes the pool, the beacon round, the
draw, the harness, the pass rule and the prediction before the round's
value exists and before any case of the subset has run with SDF. Sections
1 to 7 are not changed after the push that adds them. The result is
appended in section 8, below a line that gives the push time from
GitHub's record.

## 1. What is tested

The frozen chip: `rtl-freeze` = `keyer-s5` = ff7279b. The netlist is the
`tt_submission` artifact of gds run **51012864700**, whose
`commit_id.json` names 384d9a0, source tree 11695fe, the same tree as
`rtl-freeze` (FACTORY_LOG, F-012 6 worklog). The delays are the three SDF
files the same run wrote, from the `GDS_logs` artifact:

| Corner | File (under `runs/wokwi/final/sdf/`) | Setup / hold slack at 16.667 ns (docs/AREA.md, run 51012864700) |
|---|---|---|
| fast, 1.32 V, -40 C | `nom_fast_1p32V_m40C/tt_um_ahan17x_keyer__nom_fast_1p32V_m40C.sdf` | +9.517 / +0.053 ns |
| typical, 1.20 V, 25 C | `nom_typ_1p20V_25C/tt_um_ahan17x_keyer__nom_typ_1p20V_25C.sdf` | +7.617 / +0.223 ns |
| slow, 1.08 V, 125 C | `nom_slow_1p08V_125C/tt_um_ahan17x_keyer__nom_slow_1p08V_125C.sdf` | +2.079 / +0.498 ns |

Each SDF file holds triples (min:typ:max); the run uses the typical value
of each, Icarus's default.

## 2. The pool

Every judge in `tools/judges/` with an `rtl_case()`, the pool of the
full gate-level catalogue (`tools/gl_catalogue.py` `judges()`): **109
judges** at the commit that adds this page, uart included. A judge's id
is its file name without `test_judge_` and `.py`.

## 3. The draw

The beacon, its checks and the relays are those of `docs/catalogue.md`
section 2 (drand quicknet, FACTS_PROTOCOLS R1 to R3).

| | |
|---|---|
| **Round** | **35071012** |
| Round start | genesis 1692803367 + (35071012 - 1) x 3 = 1798016400 = **2026-12-23 09:00:00 UTC** |

The push that adds this page is made at least one hour before the round
starts; its time is recorded in section 8 from GitHub's record of the
push. Both relays must return the same randomness and signature, and
SHA-256 of the signature must equal the randomness.

`R` is the round's randomness as 64 lowercase hex characters. Each judge
id gets the key SHA-256 of the ASCII string `keyer-gl-sdf|R|id`. The draw
is the **12 judges with the smallest keys**, compared as lowercase hex
digests, in that order (`tools/gl_catalogue.py` `sdf_draw`, kept equal to
this rule by `tools/test_gl_catalogue.py`).

```python
import hashlib
R = "..."   # the round's randomness
draw = sorted(pool, key=lambda j: hashlib.sha256(("keyer-gl-sdf|%s|%s" % (R, j)).encode("ascii")).hexdigest())[:12]
```

Each drawn judge runs at each of the three corners: **36 cases**.

## 4. The harness

The case is the judge's own `rtl_case()` (at `RTL_CLK_HZ` where the
judge sets one, else 60 MHz: that number sets only how many cycles the
wire timing takes, as in the RTL run), through the pads only, as the full gate-level catalogue runs it
(`test/test_catalogue_pads.py`): the Keyer-N golden model with its own
pin-level host interfaces is compared with the netlist's pads, the
judge's line models act on the pads, the judge's own sigrok check runs on
the recording, and the outboxes are read back over SPI at the end.

With SDF, the simulated clock period is **16.667 ns** for every case
(60 MHz, the period the slack of section 1 is for; the plain gate-level
run uses 20 ns). The netlist is compiled with Icarus 13's specify paths on and
the corner's file is annotated onto the design at time zero. The
testbench changes inputs and samples outputs at points of the clock
period that the harness states and checks before the round's value is
used: an input does not change within the cells' setup or hold window of
the clock edge that samples it, and an output is sampled after the
corner's slowest clock-to-pad delay. Where these points differ from the
plain gate-level run, the harness says so on its own page.

Before any drawn case runs, the harness shows that the delays are
applied (both checks run at each of the three corners):

- **Delays present:** a pad's delay from the rising clock edge is
  measured on the netlist; it is greater than zero, and fast < typical <
  slow.
- **Negative control:** a case run at the slow corner with a clock period
  shorter than the slow corner's critical path (16.667 - 2.079 = 14.588
  ns; the control uses 10 ns) must fail the comparison.

Icarus applies path and interconnect delays; it does not evaluate the
cells' timing checks (`$setuphold`, `$width`). A setup or hold violation
shows only as a wrong value where it changes what a flop captures. The
SRAM macros' simulation model is behavioural, with no specify block, so
the SDF entries of the three SRAM instances are not applied.

## 5. Pass rule

A case passes when every pad comparison holds, the judge's check passes,
and the readback equals the model's: the same rule as the plain
gate-level run. A case that does not finish inside its job's time limit
is reported as not run, not as a pass or a fail. No case is rerun with
changed settings; a failure is reported as it is, then investigated.

## 6. Prediction

All 36 cases pass. Reason: at 16.667 ns the setup slack is positive at
all three corners and the hold slack is positive at all three (section
1), and every case runs at that period.

## 7. What a pass does not show

The pads' own delays and the board are outside the netlist (docs/
LATENCY.md). Timing checks are not evaluated (section 4). The SRAM
macros' delays are not applied (section 4). Twelve judges are a sample
of 109; the full gate-level catalogue (`gl_catalogue.yaml`) runs all 109
without delays.

## 8. Result

**The push.** GitHub's activity record for `fw`: 0cfc668, the commit that
adds sections 1 to 7, pushed 2026-12-23 05:59:17 UTC, 3 h 0 min 43 s
before the round's start (09:00:00 UTC).

**The round.** Round 35071012, fetched 2026-12-23 09:00:30 UTC with plain
curl from `api.drand.sh` and `drand.cloudflare.com`. The two answers are
identical, and SHA-256 of the signature equals the randomness:

- signature `8743e73f53a3317ca932377a8a973136fae1084ee4ab0c99de4f6a29b815b402810e140ac75436a668e25502c8a19bc4`
- randomness **R = `d566d3c11c3015a0cea7c1ce2a0aa70b22836ecd1f2137918e78fffa2a396e44`**

**The draw** (section 3, `tools/gl_catalogue.py` `sdf_draw(R)`), in key
order: am230x, max72xx, ook, ds243x, nes_gamepad, ad5626, wiegand, spdif,
swim, x2444m, miller, sda2506. All twelve passed the plain gate-level run
(`docs/GATELEVEL.md`).

The harness and the run below are the firmware session's, on branch `fw`
(6d7dedb), which is not merged yet: its files (`test/test_gl_sdf.py`,
`tools/gl_sdf.py`, `gl_sdf.yaml`, `docs/GL_SDF_HARNESS.md`) and its bug
log's numbers (FB-) are found there. The result is recorded here as that
branch wrote it, checked against the run's own logs on 2026-12-26.

**What the timing simulation leaves out: the SRAM's delay.** The timing
simulation does not include the SRAM's clock-to-output delay. The three
program-memory SRAMs are simulated with their vendored behavioural model,
whose output changes at the clock edge with no delay; Icarus aborts on
the SDF's SRAM entries, so the harness removes them
(docs/GL_SDF_HARNESS.md section 4). That delay is 6.39 ns (the 512 x 16
of tile 0) and 5.12 ns (the 256 x 16 of tiles 1 and 2) at the slow corner,
3.82 and 3.05 ns typical, 2.35 and 1.88 ns fast: the largest `IOPATH
A_CLK A_DOUT` of each macro in the run's own SDF, which static timing
analysis computed from the macro's .lib at that corner (the 512 x 16's
slow .lib table spans 6.14 to 6.56 ns). Static timing analysis covers it. The run's
slow-corner setup report (`58-openroad-stapostpnr/nom_slow_1p08V_125C/max.rpt`)
includes it: all 1000 paths listed start at an SRAM (458 at tile 0's, 301
at tile 2's, 241 at tile 1's), and the worst, from tile 0's SRAM, has its
data arrival at 15.404 ns, including 6.657 ns through the SRAM (the .lib
value with the analysis's 5% late derating), against a required time of
17.483 ns: slack +2.079 ns (section 1). A pass here shows the standard
cells' and wires' delays; the SRAM's is shown by the timing analysis, not
by this simulation.

**The registered negative control passed (FB-036).** Section 4's control,
ir_rc5 at the slow corner with a 10 ns clock, passed: 14,622 cycles
compared at the pads, the sigrok check and the readback as at 16.667 ns.
It was meant to fail. The 10 ns was chosen below the 14.588 ns critical
path of the timing analysis, but that path, like every one of the 1000
listed, starts at an SRAM, and without the SRAM's delay those paths are
about 6.3 ns shorter. The choice of 10 ns was an error in this
pre-registration (FB-036); sections 1 to 7 are unchanged.

**The replacement control (F-020): a period measured to fail.** Ahan
decided to use a period at which the same case is measured to fail. ir_rc5
at the slow corner, one simulator process from reset at each period, on
2026-12-23 on this Mac (`test/test_gl_sdf.py` `test_sdf_sweep`):

| Period | Result |
|---|---|
| 10.0 ns | passed (the registered control) |
| 9.5 ns | passed |
| 9.0 ns | passed |
| 8.5 ns | passed |
| 8.0 ns | passed |
| 7.5 ns | failed: cycle 5483, uo5 (pin 21) model 0, design 1 |
| 7.0 ns | failed: cycle 5483, uo5 (pin 21) model 0, design 1 |

The replacement control: **7.5 ns**, the longest period measured to fail.
The workflow runs it at the slow corner and requires the comparison to
fail before any drawn case runs (`tools/gl_sdf.py` `CONTROL_CLK_PS`). The
drawn cases still run at 16.667 ns, without the SRAM's delay, as section 4
says.

**The SRAM's delay added: the 10 ns control rerun.** As a separate check
(F-020), a build of the harness with the SRAM's clock-to-output delay
added (`test/Makefile` `SDF_SRAM=1`: a copy of the SRAM model whose output
follows the clock edge by the delays above, 6.387 and 5.123 ns at the slow
corner, taken from the same SDF by `tools/gl_sdf.py sram-model`) ran
ir_rc5 at the slow corner on 2026-12-23 on this Mac:

| Period | Result |
|---|---|
| 16.667 ns | passed, 14,622 cycles |
| 10.0 ns | failed: cycle 4849, uo5 (pin 21) model 1, design 0 |

With the SRAM's delay in, the registered 10 ns control fails, as section 4
expected. The workflow repeats this check on GitHub and requires the same
two outcomes. This build is only for that check; the 36 cases do not use
it.

**On GitHub: the checks.** gl_sdf 51424814245, on fw 6d7dedb, started
2026-12-23 19:57 UTC, finished 22:43 UTC. The SDF annotation check
changed the clock-to-pad delays at every corner (2 pads checked; clock to
pad 1036 to 1847 ps fast, 1490 to 2733 ps typical, 2280 to 4253 ps slow).
The control at 7.5 ns failed as required, at the same cycle as on this
Mac: cycle 5483, uo5 (pin 21), model 0, design 1. The SRAM-delay check
gave the same two outcomes as on this Mac: passed at 16.667 ns; failed at
10 ns at cycle 4849, uo5 (pin 21), model 1, design 0.

**On GitHub: the 36 cases.** All run at 16.667 ns, without the SRAM's
delay, one job per judge and corner:

| Judge | fast 1.32 V −40 °C | typical 1.20 V 25 °C | slow 1.08 V 125 °C |
|---|---|---|---|
| am230x | passed | passed | passed |
| max72xx | passed | passed | passed |
| ook | passed | passed | passed |
| ds243x | passed | passed | passed |
| nes_gamepad | passed | passed | passed |
| ad5626 | passed | passed | passed |
| wiegand | passed | passed | passed |
| spdif | passed | passed | passed |
| swim | passed | passed | passed |
| x2444m | passed | passed | passed |
| miller | passed | passed | passed |
| sda2506 | passed | passed | passed |

**36 run, 36 passed, 0 failed, 0 not run** (12 of 12 at each corner).
A pass compares the pads with the golden model every cycle, runs the
judge's sigrok check and reads the outbox back, as in the plain
gate-level run. The longest case job took 57 min (swim, slow corner).

What this shows: with the standard cells' and wires' delays of the routed
chip at each of the three corners, the twelve drawn cases behave at the
pads exactly as with zero delays. What it does not show: the SRAM's delay
(covered by the timing analysis above), the pads and the board, and the
97 judges that were not drawn.

**QA's red team 15 and these 36 cases (corrected 2026-12-26, BUGS 197).**
This page said until 2026-12-26 that the 36 cases had not run and that the
gaps red team 15 found (P3 in `docs/QA.md` on branch `qa`; BUGS 196) were
fixed first. That was wrong: the cases ran on 2026-12-23 on `fw`'s
harness, before those fixes. What each gap means for them:

- IRQ (G3): `fw`'s harness compared IRQ where the netlist showed 0 or 1.
  In the 36 logs IRQ was undefined in 0 of 2,234,718 cycles, so every
  cycle was compared and the results are the same under the new rule.
- The clock (G6): `fw`'s harness sets its own period, 16.667 ns; the gap
  was in master's harness.
- "Delays present" (G2): the check of section 4 compares two pads' delays
  and would also pass an SDF that has lost the flops' clock-to-Q delay.
  No check of these 36 cases rules that out by count. Master's
  `test/sdf_delays.py` does count: on the same three SDF files 51,737
  IOPATH entries matched, 25 on clkload outputs the netlist leaves
  unconnected, none unmatched. So the files are complete; that `fw`'s
  annotation applied all of them is shown by its two pads and its controls
  alone.
- A netlist-side control (G4): these cases have the 7.5 ns control and the
  SRAM-delay check above, both on the netlist.

The extension (section 9) repeats the twelve drawn judges on master's
harness, which has these checks and the SRAM's delay.

## 9. Extension beyond the pre-registered subset

**This section is an extension, not part of the pre-registered subset.**
Sections 1 to 8 stand on their own; nothing here changes their count.
Ahan asked for it on 2026-12-26, after the subset's result was known
(DECISIONS D-111). The rules below were pushed before any batch ran. One
judge of the extension had run before that: `ir_rc5`, the control's case,
locally at each corner to check that the harness works with these netlists
(14,622 cycles, passed at all three; on the doubled delays it failed at
cycle 5,483, uo5). Its counted result is the one of its batch.

**Which judges, in which order.** The 97 judges of the pool that were not
drawn, in the order of the same keys as section 3 (the 13th smallest key
first), so the order was not chosen. Batches 1 to 4 have 20 judges each,
batch 5 the last 17 (`ir_rc5`, which section 8 ran as a control, is among
the 97). Batch 6 repeats the twelve drawn judges on this section's harness;
their pre-registered result stays the one in section 8.
`python3 tools/gl_catalogue.py sdf-ext` prints the batches.

**The harness.** The same netlist, SDF files and cases as sections 1 and
4, run by `.github/workflows/gl_sdf_ext.yaml`: `test/sdf_delays.py` writes
each corner's delays into the netlist, as `gl_full` does
(`docs/VERIFICATION.md` 7b), and `test/test_catalogue_pads.py` runs the
judge at 16.666 ns. It differs from section 4 in three ways:

- **The SRAMs' clock-to-output delay is included** (tile 0's 6.39 ns, tiles
  1 and 2's 5.10 ns at the slow corner), which section 8's cases leave out.
- A cell's delays to one output are merged into one per edge: the largest
  at the slow and typical corners, the smallest at the fast one.
- The chip's clock is the test clock delayed by a fixed part of the
  period, so that input and output pads keep the same margin.

As in section 4, setup and hold windows are not checked.

**Controls, in every batch's run.** `sdf_delays.py` must match every delay
entry and must refuse an SDF whose flops have lost theirs; `ir_rc5` on a
netlist with twice the slow corner's delays must fail at the pads. A batch
whose controls did not behave is not counted.

**Pass rule.** Section 5's. A case that fails stays in the table as failed
and is investigated in writing; no case is rerun with changed settings. A
job lost to GitHub (no simulator result) is reported as not run, and only
such a job may be run again, with both runs named.

**Expected.** All pass: the slack is positive at all three corners
(section 1), and every judge passes without delays (`docs/GATELEVEL.md`).

### Results of the extension

Extension results, not part of the pre-registered count. "Cycles compared"
is per corner, and is the number the same judge compared without delays
(`gl_catalogue` 51659529779).

| Batch | Run (commit) | Judges | Cases passed | Cycles compared | Controls |
|---|---|---|---|---|---|
| 1 of 6 | `gl_sdf_ext` 51911919032 (29b5bbd) | 20 | 60 of 60 | 4,864,161 | all as they must: 6 of 6 model-side controls report the mismatch, the SDF without flop delays is refused, `ir_rc5` on doubled delays fails at cycle 5,483 (uo5) |
| 2 of 6 | `gl_sdf_ext` 51917770820 (6c76611) | 20 | 60 of 60 | 4,057,689 | the same, all as they must |
| 3 of 6 | `gl_sdf_ext` 51921723543 (1568694) | 20 | 60 of 60 | 4,911,579 | the same, all as they must |
| 4 of 6 | `gl_sdf_ext` 51927938849 (33fbf1d) | 20 | 60 of 60 | 4,531,587 | the same, all as they must |
| 5 of 6 | `gl_sdf_ext` 51933603996 (d615ca3) | 17 | 51 of 51 | 4,149,243 | the same, all as they must |
| 6 of 6 | `gl_sdf_ext` 51937401811 (0c1dfda) | 12 | 36 of 36 | 2,234,718 | the same, all as they must |

**Batches 1 to 5 together: all 97 judges that were not drawn, 291 of 291
cases passed, 22,514,259 cycles compared, no job lost and none rerun.**
Batch 6 repeats the twelve drawn judges and adds nothing to this count:
36 of 36, the same verdicts as section 8, now with the SRAMs' delay
included. The pre-registered result stays section 8's run. With it, every
one of the 109 catalogue judges has passed with the layout's delays at all
three corners.

Batches 1 and 2 run on netlists with 51,737 cell delays and 108,118
(fast), 108,117 (typical) or 108,111 (slow) of the SDF's 108,309 wire
delays. The rest, 191 to 198 per corner, were in a form
`test/sdf_delays.py` did not read, and it did not say so (BUGS 199, found
through QA's P3b after batch 1). Each of them is 0.000 ns, or 0.001 ns on
an SRAM test input tied low, so no result depends on them. From batch 3
on all 108,309 are placed and the script refuses a file it cannot read
whole.

#### Batch 1

| Judge | Cycles compared | fast | typical | slow |
|---|---|---|---|---|
| avr_isp | 102,783 | passed | passed | passed |
| jtag_stm32 | 100,100 | passed | passed | passed |
| adns5020 | 43,000 | passed | passed | passed |
| avr_pdi | 61,540 | passed | passed | passed |
| usb_packet | 85,000 | passed | passed | passed |
| dcf77 | 140,640 | passed | passed | passed |
| uart | 54,690 | passed | passed | passed |
| nrf24l01_m3 | 86,500 | passed | passed | passed |
| rgb_led_spi | 113,800 | passed | passed | passed |
| dmx512 | 58,664 | passed | passed | passed |
| ds2408 | 96,080 | passed | passed | passed |
| ir_sirc | 86,300 | passed | passed | passed |
| lm75 | 53,900 | passed | passed | passed |
| ook_oregon | 109,892 | passed | passed | passed |
| maple_bus | 41,850 | passed | passed | passed |
| arm_tpiu | 120,560 | passed | passed | passed |
| adxl345 | 38,240 | passed | passed | passed |
| pjon | 102,588 | passed | passed | passed |
| mdio | 79,460 | passed | passed | passed |
| adf435x | 45,800 | passed | passed | passed |

#### Batch 2

| Judge | Cycles compared | fast | typical | slow |
|---|---|---|---|---|
| nrf24l01 | 86,500 | passed | passed | passed |
| pca9571 | 75,179 | passed | passed | passed |
| em4100 | 49,200 | passed | passed | passed |
| i2s | 16,588 | passed | passed | passed |
| aud | 35,800 | passed | passed | passed |
| sdcard_spi | 68,760 | passed | passed | passed |
| st7735 | 54,580 | passed | passed | passed |
| ltc26x7 | 81,000 | passed | passed | passed |
| sdcard_sd | 79,504 | passed | passed | passed |
| t55xx | 99,140 | passed | passed | passed |
| ds28ea00 | 129,993 | passed | passed | passed |
| lfast | 16,648 | passed | passed | passed |
| enc28j60 | 93,400 | passed | passed | passed |
| stepper_motor | 43,100 | passed | passed | passed |
| ssi32 | 81,980 | passed | passed | passed |
| mcp230xx | 88,950 | passed | passed | passed |
| dsi | 25,341 | passed | passed | passed |
| usb_power_delivery | 129,400 | passed | passed | passed |
| mxc6225xu | 72,200 | passed | passed | passed |
| graycode | 25,300 | passed | passed | passed |

#### Batch 3

| Judge | Cycles compared | fast | typical | slow |
|---|---|---|---|---|
| seven_segment | 61,260 | passed | passed | passed |
| edid | 146,000 | passed | passed | passed |
| pan1321 | 104,900 | passed | passed | passed |
| sae_j1850_vpw | 34,480 | passed | passed | passed |
| onewire_link | 52,700 | passed | passed | passed |
| mlx90614 | 113,800 | passed | passed | passed |
| rfm12 | 43,146 | passed | passed | passed |
| morse | 108,300 | passed | passed | passed |
| nunchuk | 70,200 | passed | passed | passed |
| tlc5620 | 45,520 | passed | passed | passed |
| atsha204a | 118,800 | passed | passed | passed |
| sdq | 70,000 | passed | passed | passed |
| tdm_audio | 99,675 | passed | passed | passed |
| tca6408a | 109,000 | passed | passed | passed |
| usb_hid_keyboard | 185,300 | passed | passed | passed |
| xfp | 72,900 | passed | passed | passed |
| midi | 17,692 | passed | passed | passed |
| caliper | 33,620 | passed | passed | passed |
| eeprom24xx | 118,500 | passed | passed | passed |
| nrf905 | 31,400 | passed | passed | passed |

#### Batch 4

| Judge | Cycles compared | fast | typical | slow |
|---|---|---|---|---|
| cfp | 68,280 | passed | passed | passed |
| rc_encode | 54,920 | passed | passed | passed |
| sbus_futaba | 56,300 | passed | passed | passed |
| st25r39xx_spi | 67,840 | passed | passed | passed |
| ade77xx | 45,228 | passed | passed | passed |
| xy2_100 | 24,600 | passed | passed | passed |
| ltc242x | 76,800 | passed | passed | passed |
| usb_request | 79,640 | passed | passed | passed |
| qi | 42,750 | passed | passed | passed |
| em4305 | 150,920 | passed | passed | passed |
| cjtag | 103,200 | passed | passed | passed |
| spiflash | 44,700 | passed | passed | passed |
| amulet_ascii | 102,200 | passed | passed | passed |
| ad79x0 | 22,120 | passed | passed | passed |
| flexray | 20,124 | passed | passed | passed |
| spiflash_m3 | 107,700 | passed | passed | passed |
| cec | 109,200 | passed | passed | passed |
| arm_etmv3 | 157,366 | passed | passed | passed |
| pjdl | 33,608 | passed | passed | passed |
| sle44xx | 143,033 | passed | passed | passed |

#### Batch 5

| Judge | Cycles compared | fast | typical | slow |
|---|---|---|---|---|
| jtag_ejtag | 63,900 | passed | passed | passed |
| onewire_network | 99,500 | passed | passed | passed |
| microwire | 85,720 | passed | passed | passed |
| dali | 45,000 | passed | passed | passed |
| modbus | 150,675 | passed | passed | passed |
| ir_nec | 87,904 | passed | passed | passed |
| cc1101 | 40,200 | passed | passed | passed |
| eeprom93xx | 34,240 | passed | passed | passed |
| ds1307 | 74,900 | passed | passed | passed |
| sdcard_spi_m3 | 70,260 | passed | passed | passed |
| mrf24j40 | 39,020 | passed | passed | passed |
| ir_rc5 | 14,622 | passed | passed | passed |
| sipi | 33,624 | passed | passed | passed |
| arm_itm | 66,134 | passed | passed | passed |
| rtc8564 | 83,023 | passed | passed | passed |
| lin | 27,959 | passed | passed | passed |
| ir_rc6 | 366,400 | passed | passed | passed |

#### Batch 6 (repeat of the twelve drawn; section 8 has their pre-registered result)

| Judge | Cycles compared | fast | typical | slow |
|---|---|---|---|---|
| am230x | 28,230 | passed | passed | passed |
| max72xx | 16,600 | passed | passed | passed |
| ook | 24,249 | passed | passed | passed |
| ds243x | 102,760 | passed | passed | passed |
| nes_gamepad | 37,360 | passed | passed | passed |
| ad5626 | 41,600 | passed | passed | passed |
| wiegand | 79,700 | passed | passed | passed |
| spdif | 39,120 | passed | passed | passed |
| swim | 163,879 | passed | passed | passed |
| x2444m | 39,400 | passed | passed | passed |
| miller | 61,908 | passed | passed | passed |
| sda2506 | 110,100 | passed | passed | passed |
