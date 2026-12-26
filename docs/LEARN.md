# Learning a protocol by listening to it

Branch `learn`, cut from master e1bffc6 on 2026-12-24. Nothing under
`src/`, `info.yaml` or `macro/` changes: the chip is the frozen one
(`rtl-freeze` = `keyer-s5`).

## Progress

| Step | State |
|---|---|
| 1. Pre-registration: pool, round, pass rule, prediction (sections 1 to 9) | **done**, pushed before the round |
| 2. The draw (section 10) | **done**: round 35095612 fetched 05:30:25 UTC, the 20 are in section 10 |
| 3. Rig: speaker on tile 1, tile 0's capture engine as listener, the check on tile 2 (`tools/learn_rig.py`) | **done** on the golden model (`python3 -m pytest tools/test_learn_rig.py`, 16 tests); a fast single-tile check for development only (`check --quick`, `tools/learn_regress.py`), refused in the run |
| 4. Case files for the drawn and the development protocols (`tools/learn_cases/`) | **done**: all 58 protocols of the pool have an accepted case file (on this Mac). The 20 drawn ones, 12 held-out and 11 kept-back development ones are on branch `learn-cases` until the learner is frozen; they are accepted again on GitHub before the run (`[learn-accept]`) |
| 5. The learner, `tools/keyerlearn.py`, developed on protocols outside the 20 | **done, frozen**: SHA-256 in section 10. Two blind designs, the first carried forward and extended by six family subagents, merged; 222 learner tests; development material 127 of 137; last check on the 11 kept-back protocols 7 of 11 (default 27) |
| 6. The 20, run once; results in section 11 | **done**: run once (51655991321, 2026-12-24 19:49 to 2026-12-25 01:52 UTC): **8 of 20 pass, against a prediction of 5**; every result and failure in section 11, the files in `docs/learn_run.json`. dcf77 counted a fail (GitHub's artifact service failed before the learner ran, default 29); run again as a supplement it learned and passed 2 of 3 trials, a fail either way |
| 7. Controls: shuffled labels, wrong program | **done** in the run: shuffled labels declined on all 19 the learner ran on; changed message rejected all 8 passing programs; wrong program rejected on 3 and accepted on 5 whose first inbox byte is not on the wire (section 11) |
| 8. The same runs replayed into the RTL on GitHub | **done** in the run: all 60 RTL replay jobs of the 20 equal to the model on every pad in every cycle replayed |
| 9. Bench version | **done** on the model: steps in `docs/LEARN_BENCH.md` (the style of BENCH section 8), tool `tools/bench_learn.py`; with the frozen learner `bench_learn.py model --jitter 2 --seed model` passes (a 7E2 line at 12,345 baud from a source on its own clock, 2 cycles of jitter: learned in 46 words, sigrok read 6 of 6 fresh messages from the sampler and from tile 0's capture). For the bench on 25 or 26 December |
| 10. Playground box | **done** and merged into this branch after the run: the box in the browser playground shows a recording, the learned description and the replayed waveform for uart and seven development protocols, with the frozen learner (its writer checked it in a browser; `pytest tools/test_playground_learn.py` 15 passed here) |

To resume after a stop: read this table, then the last entry of section
12 (the log), and go on with the first step that is not done.

## 1. What is tested

Whether Keyer can learn a wire format from recordings of it alone, with
no one writing a program for that format, and how often.

The loop runs on the frozen three-tile chip:

1. **Speaker.** Tile 1 runs an existing catalogue program, unchanged, as
   the unknown device. The experimenter sends it messages through its
   inbox, as the program's host would.
2. **Listener.** Tile 0 runs no program. Its capture engine records the
   speaker's pins as the chip's capture engine does (docs/CAPTURE.md):
   one entry per change of a four-pin group, a 12-bit count of clock
   cycles between entries, at most 511 entries in tile 0's memory. The
   host drains the entries over SPI.
3. **Learner.** `tools/keyerlearn.py` receives the recordings, each
   labelled with the bytes that were sent, and nothing else (section 5).
   It writes a description of the format it found and a Keyer program
   that sends any new message in that format.
4. **Check.** Tile 2 runs the learned program with messages it has never
   seen, and the protocol's existing judge decides (section 7).

## 2. Who knows what

Three parts, kept apart by what each is given.

- **The rig and the case files** know the judge: they run the speaker,
  make the recordings and call the judge. They are written before the
  learner sees any recording and never read the learner.
- **The learner** is one program. It is given a recordings file and the
  chip's own tools (the assembler `tools/keyerasm.py`, the instruction
  table `tools/keyer_isa.py` and the simulator of one tile
  `tools/keyersim.py`), which describe the chip and no protocol. It runs
  as a separate process in a directory that holds those files and the
  recordings file and nothing else. On GitHub the learner's job checks
  out nothing: it downloads an artifact with exactly those files. The
  recordings file names no protocol: a case is a number.
- **The learner's writer** (a Claude subagent, and this session when it
  edits the learner) works from this page, the chip's documents and the
  development protocols. It does not open the firmware, the judge, the
  task sheet, the fact sheet or the case file of any of the 20 drawn
  protocols, and it does not see a recording of one before the run of
  section 7. General knowledge of line codes (NRZ, Manchester, pulse
  width, clocked serial, parity, CRC) is the learner's hypothesis space,
  as it is a human reverse engineer's.

What cannot be undone: this session read parts of `fw/` for earlier
tasks (the timing proof read `midi.s`, `tca6408a.s` and `microwire.s`
closely, and the timing checker's verdict for every program). That is
stated here so the result can be weighed with it.

## 3. The pool

A judge of `tools/judges/` is in the pool when its `rtl_case()`, at the
judge's `RTL_CLK_HZ` (60 MHz where it names none),

- has no line model (`models` is empty: nothing outside the chip drives
  a pin, so Keyer only transmits),
- has a host message (`inbox` is not empty),
- fits a 256-word tile (no `max_words` above 256),
- names one to four pins that a tile can drive (`uio` 0-7, `uo` 18-23):
  the width of one capture group,

and it is not `uart`, the reference judge the rig is built on. The rule
is `tools/learn_pool.py` (`python3 tools/learn_pool.py pool`). At the
commit that adds this page it gives **58 of the 109 judges**:

ad5626, adf435x, adns5020, am230x, arm_etmv3, arm_itm, arm_tpiu, caliper,
cec, dali, dcf77, dmx512, dsi, em4100, em4305, enc28j60, flexray,
graycode, i2s, ir_nec, ir_rc5, ir_rc6, ir_sirc, jtag_ejtag, jtag_stm32,
lfast, lin, ltc242x, ltc26x7, max72xx, midi, miller, mlx90614, morse,
mrf24j40, ook, ook_oregon, pjdl, pjon, qi, rc_encode, rgb_led_spi,
sae_j1850_vpw, sbus_futaba, sda2506, sdcard_sd, sdq, sipi, spdif, ssi32,
st7735, stepper_motor, t55xx, tdm_audio, tlc5620, wiegand, x2444m,
xy2_100.

Left out by the rule: 48 judges with a line model (a device answers, so
the wire is not Keyer's alone), `aud` and `seven_segment` (six and seven
pins), and `uart`. No judge is left out by hand.

## 4. The draw

The beacon, its checks and the relays are those of `docs/catalogue.md`
section 2 (drand quicknet, FACTS_PROTOCOLS R1 to R3).

| | |
|---|---|
| **Round** | **35095612** |
| Round start | genesis 1692803367 + (35095612 - 1) x 3 = 1798090200 = **2026-12-24 05:30:00 UTC** |

The push that adds this page is made at least one hour before the round
starts; its time is recorded in section 10 from GitHub's record of the
push. Both relays must return the same randomness and signature, and
SHA-256 of the signature must equal the randomness.

`R` is the round's randomness as 64 lowercase hex characters. Each pool
id gets the key SHA-256 of the ASCII string `keyer-learn|R|id`. The
**test** is the 20 ids with the smallest keys, compared as lowercase hex
digests. The other 38, in key order, are the **development** protocols:
the learner is developed on them, taken in that order, as many as time
allows.

```python
import hashlib
R = "..."   # the round's randomness
order = sorted(pool, key=lambda j: hashlib.sha256(("keyer-learn|%s|%s" % (R, j)).encode("ascii")).hexdigest())
test, development = order[:20], order[20:]
```

## 5. The recordings

**One clock.** Speaker, listener and check run at the judge's
`RTL_CLK_HZ`, the clock of the judge's own RTL case. The firmware
derives its timing from the clock, so the wire timing is the
protocol's; the listener's time step is one cycle of that clock.

**Messages.** A protocol's case file (`tools/learn_cases/<id>.py`,
section 6) says what one message of the speaker's host interface is: a
fixed number of inbox bytes, each with the values it may take. A
recording is one run of the speaker from reset with a list of messages
in its inbox, and is labelled with exactly those bytes, message by
message. The experimenter chooses the messages by this rule, the same
for every protocol, from a random generator seeded with SHA-256 of
`keyer-learn-train|R|id|0`:

1. one random message, alone;
2. every copy of it with one bit of one byte flipped that the case file
   accepts as a message, each alone;
3. 16 more random messages, each alone;
4. 4 runs with as many random messages as the judge's RTL case sends.

**Listening.** The speaker's pins reach tile 0's capture engine as the
chip routes them: `uio` pins in one group are watched directly; `uo`
pins are looped back to `ui[4..7]` (LOOP, SEMANTICS 18.3), and a `uio`
pin that must be watched beside `uo` pins is passed to a spare `uo` pin
first (PASS, 18.2), which adds two cycles that the rig takes off again.
The engine is armed before the speaker starts, with no trigger
condition. A run with more changes than the 511 entries hold is
recorded again from reset with the engine armed later, and the windows
are joined where they overlap (the speaker is deterministic); at most 8
windows a run. A run that needs more is not recorded, and the protocol
is run with what could be recorded.

**What the learner is given**, for each case: the clock in Hz; for each
watched pin its pad (so that the learned program drives the same pad)
and that `uio` pads have pull-ups; and for each recording the messages
and the capture entries, as drained, with the cycle each window was
armed at. Nothing else: no name, no pin names, no bit rate, no judge.

## 6. Case files

`tools/learn_cases/<id>.py` is written from the protocol's judge and
task sheet, by a session that does not write the learner, and holds:

- `MESSAGE`: for each byte of one message, the set of values it may
  take, and `valid(message)` where bytes depend on each other. Where the
  host interface has commands, counts or options, the message keeps the
  shape of the judge's RTL case (the same command, the same length), and
  only bytes that carry data vary.
- `N`: the number of messages the judge's RTL case sends.
- `judge(rig, messages)`: the judge's `rtl_case()` check and the checks
  of its `test_<id>_rtl_case`, with the message list replaced. It adds
  no check and drops none.
- `cycles(messages, clk_hz)`: the judge's run length for those messages.

Each case file is accepted only if, on the golden model, the speaker's
own firmware passes `judge()` for 3 random message lists, and fails it
when one bit of one message is changed after the judge has been told
the original.

## 7. The check and the pass rule

For each drawn protocol, once:

1. The rig records the runs of section 5 and writes the recordings
   file.
2. The learner runs on that file. It may decline (it found no format it
   can send); that is a fail, with its reason.
3. The rig assembles the learned program for tile 2 (at most 256
   words). A program that does not assemble is a fail.
4. Three trials. In each, tile 2 runs the learned program with `N`
   random messages from a generator seeded with SHA-256 of
   `keyer-learn-test|R|id|trial` (trial 1, 2, 3), given through
   thread 0's inbox as the same bytes the speaker would get, and
   `judge(rig, messages)` decides. The program may use both threads.

**A protocol passes when all three trials pass.** The table also gives
the trials passed out of three. No protocol is run a second time with a
changed learner: the learner's file is committed, with its SHA-256 in
section 10, before the first drawn recording is made, and the 20 are run
with that file.

Every run (recordings and trials) is made on the Keyer-N golden model
with its pin-level host, and the same inputs are then replayed into the
three-tile RTL from reset on GitHub, comparing every pad in every cycle
(the method of `test/test_concurrency.py`). The SPI bytes the host reads
back, the capture entries among them, pass over a pad, so a run that
matches gives the same recording. If the replay of a protocol's runs
does not fit a job's time limit, the three trials are replayed first,
then the recordings in order, and the table says how many were.

## 8. Controls

- **Shuffled labels.** For every drawn protocol, the same recordings
  with the labels of the single-message runs moved one place along
  (recording k gets the label of recording k + 1) are given to the same
  learner. It must decline, or its program must fail the judge in all
  three trials.
- **Wrong program.** For every protocol that passes, the learned program
  with one instruction added, which complements the first byte it takes
  from the inbox, must fail the judge in all three trials.
- **The judge accepts the original.** The case-file check of section 6.

## 9. Prediction

**5 of the 20 pass** (between 3 and 8 would not surprise).

Reason, written before the learner exists. Of the 58, about 20 look
like clocked serial frames with a fixed length (a chip select, a clock,
a data line): the learner should manage perhaps half of them, losing
the rest to a judge's timing rule, a check field it cannot find or a
frame too long for the capture memory. About 15 are single-wire pulse
or phase codes, where data-dependent lengths and long carriers make
both the recording and the program harder: perhaps one in four. The
rest packetise, compress or compute (trace streams, a time code,
Morse's table, running status, arithmetic checksums, 10 Mbit/s lines
the program cannot bit-bang): close to none. That is about 14 of 58, a
quarter, so 5 of 20.

Sections 1 to 9 are not changed after the push that adds them, except
by an amendment written below, dated, and pushed before the round
starts.

## 10. The draw, as it happened

**The push.** GitHub's activity record for `learn`: ab4b73b, the commit
that adds sections 1 to 9, created the branch at 2026-12-24 04:08:23 UTC,
1 h 21 min 37 s before the round's start (05:30:00 UTC). At 04:29 UTC
both relays answered the round's address with an empty body.

**The round.** Round 35095612, fetched 2026-12-24 05:30:25 UTC with plain
curl from `api.drand.sh` and `drand.cloudflare.com`. The two answers are
identical, and SHA-256 of the signature equals the randomness:

- signature `869168f1c7dd449522dacb60c68c728e9072c3f818e1287a4d29580096bc058533b76f25497f99194a873f2ca5f184eb`
- randomness **R = `c5b31224fc25f271199dd04e1d4494a803d1656b244b4d3ecd8cf9086a3e2f58`**

**The test** (section 4, `python3 tools/learn_pool.py draw R`), in key
order: arm_etmv3, ssi32, tlc5620, dcf77, lin, jtag_ejtag, sbus_futaba,
sipi, graycode, ir_rc6, ir_nec, am230x, em4305, dmx512, rc_encode,
spdif, miller, morse, lfast, t55xx.

**The development protocols**, in the order they may be taken: sdq,
flexray, x2444m, arm_itm, tdm_audio, rgb_led_spi, adns5020, i2s,
enc28j60, stepper_motor, arm_tpiu, sae_j1850_vpw, em4100, sda2506,
ltc26x7, st7735, pjdl, sdcard_sd, qi, midi, caliper, ad5626, ltc242x,
dsi, ook_oregon, mlx90614, xy2_100, wiegand, ir_rc5, jtag_stm32, cec,
ook, max72xx, dali, pjon, ir_sirc, adf435x, mrf24j40.

`dali`'s case file was written before the draw as the pattern for the
others; the draw put it among the development protocols. No recording
of any pool protocol had been given to a learner before the draw: the
learner's writers had `uart` and speakers they made up.

The learner, frozen on 24 December 2026 at about 14:55 UTC:
`tools/keyerlearn.py`, SHA-256
`5eef85449c4dedab53a0bdc6a24f30db921948a85ff24736b3cde884c47d7a29`,
first on this branch in commit 7543848 (the merge of `learn-m` and
`learn-cases`). It is the first of the two blind designs, extended by
six family subagents and merged (defaults 22 to 27). No recording of a
drawn protocol had been made when it was frozen (the rig refuses them
outside the run). The 20 are run with this file, once (default 28).

## 10a. Additions after the draw, before the run

Sections 1 to 9 stand as pushed. What follows was added after the
round, before any drawn recording was made, and is marked as such in
the results.

**A control added: the changed message.** The first development run on
GitHub showed the wrong-program control of section 8 passing where it
should fail on three protocols (rgb_led_spi, sdq, x2444m). Their first
inbox byte is a count or a command that the format does not put on the
wire, the learned program reads it and throws it away, and so its
complement changes nothing. The control is kept and reported as
registered. A second control is added for every protocol that passes:
in each of the three trials the learned program is given the trial's
messages with one bit of one message changed (a bit the case file lets
vary), and the judge is told the unchanged messages. It must fail all
three (`learn_rig.py changed_message`).

**Readings of the frozen text, fixed before the run** (an independent
review of the harness, 2026-12-24; commit 84f40c1):

- Section 5, "a run that needs more is not recorded": the rig kept such
  a run's first 8 windows, marked incomplete. It now leaves the run out
  of the file, as the text says. A run on which the engine reports
  lost entries, or whose windows do not join, is left out too.
- Section 5, "nothing else": the file's `end` was the judge's run
  length and its `case` the protocol's place in the draw. `end` is now
  the cycle of the last capture entry, and `case` is 0.
- Section 8, wrong program: where the learned program has no POP
  instruction, or no longer fits in 256 words with the added
  instruction, the control is reported as "not testable", not as held.
- Section 2, the learner's process: on GitHub it runs with the runner
  image's Python (3.12), an empty environment, a new directory holding
  the five files, a network namespace with no interface, and a limit
  of 3600 s, for the true labels and again for the shuffled ones. A
  learner stopped by the limit has not learned, whatever it left.
- The judge's view of a run counted cycles from reset where the trace
  counts from the firmware's start; both now count from the start.
  Every case file is accepted again on GitHub with this fix
  (`[learn-accept]`) before the run, and each protocol's check job
  accepts its case file once more and records the outcome.
- A protocol whose jobs fail or run out of time appears in the table as
  a fail with the reason. The run is started by a commit message that
  begins with `[learn-run]`, and is refused once `docs/learn_run.json`
  exists.

**Not changed, and worth knowing:** with the shuffled labels, the runs
of several messages keep their true labels (the rule of section 8 moves
single-message labels only). Trial messages are drawn independently of
the training messages; the table says how many coincide.

## 11. Results

The run of the 20: GitHub run 51655991321, commit ff7dcd7, started
2026-12-24 19:49 UTC and finished 2026-12-25 01:52 UTC (6 h 3 min, most
of it the RTL replay of long recordings). Every result names the frozen
learner's SHA-256 (`5eef8544...`). The report's files are in
`docs/learn_run.json`, unchanged except that dcf77, which has no result
file, has a row saying why.

**8 of the 20 pass. The prediction was 5, with 3 to 8 not a surprise:
the result is at the top of that range.** The last check on the
kept-back development protocols (default 27, 6 of 11) pointed to about
11; the drawn 20 came out lower than that, at 40%.

The table, as the run's report wrote it (dcf77's row is a fail by
section 10a; default 29):

| Protocol | Clock | Recorded | Learner | Words | Trials | Result | Shuffled labels | Wrong program | Changed message | On the RTL |
|---|---|---|---|---|---|---|---|---|---|---|
| arm_etmv3 | 60 MHz | 74 of 74 runs, 74 windows | declined | - | - | fail | declined | - | - | 74 of 74 runs, 0 of 0 trials, 14.3M cycles, equal |
| ssi32 | 8 MHz | 115 of 115 runs, 345 windows | learned | 92 | 3 of 3 | **pass** | declined | rejected | rejected | 229 of 354 runs, 3 of 3 trials, 24.8M cycles, equal |
| tlc5620 | 60 MHz | 33 of 33 runs, 33 windows | declined | - | - | fail | declined | - | - | 33 of 33 runs, 0 of 0 trials, 1.2M cycles, equal |
| dcf77 | - | - | no verdict | - | - | fail | - | - | - | - |
| lin | 2 MHz | 50 of 50 runs, 50 windows | learned | 110 | 3 of 3 | **pass** | declined | rejected | rejected | 59 of 59 runs, 3 of 3 trials, 2.2M cycles, equal |
| jtag_ejtag | 60 MHz | 93 of 93 runs, 93 windows | learned | 213 | 3 of 3 | **pass** | declined | **accepted** | rejected | 102 of 102 runs, 3 of 3 trials, 11.0M cycles, equal |
| sbus_futaba | 10 MHz | 102 of 102 runs, 102 windows | declined | - | - | fail | declined | - | - | 102 of 102 runs, 0 of 0 trials, 7.8M cycles, equal |
| sipi | 60 MHz | 90 of 90 runs, 90 windows | declined | - | - | fail | declined | - | - | 90 of 90 runs, 0 of 0 trials, 4.3M cycles, equal |
| graycode | 60 MHz | 77 of 77 runs, 85 windows | declined | - | - | fail | declined | - | - | 61 of 85 runs, 0 of 0 trials, 21.7M cycles, equal |
| ir_rc6 | 10.8 MHz | 38 of 38 runs, 90 windows | learned | 98 | 3 of 3 | **pass** | declined | rejected | rejected | 65 of 99 runs, 3 of 3 trials, 22.1M cycles, equal |
| ir_nec | 1 MHz | 29 of 29 runs, 145 windows | declined | - | - | fail | declined | - | - | 145 of 145 runs, 0 of 0 trials, 16.8M cycles, equal |
| am230x | 2 MHz | 53 of 53 runs, 53 windows | learned | 49 | 3 of 3 | **pass** | declined | **accepted** | rejected | 62 of 62 runs, 3 of 3 trials, 2.6M cycles, equal |
| em4305 | 6 MHz | 0 of 53 runs, 0 windows | declined | - | - | fail | declined | - | - | 171 of 424 runs, 0 of 0 trials, 25.5M cycles, equal |
| dmx512 | 12 MHz | 117 of 117 runs, 117 windows | learned | 44 | 3 of 3 | **pass** | declined | **accepted** | rejected | 126 of 126 runs, 3 of 3 trials, 9.3M cycles, equal |
| rc_encode | 200 kHz | 37 of 37 runs, 37 windows | declined | - | - | fail | declined | - | - | 37 of 37 runs, 0 of 0 trials, 3.2M cycles, equal |
| spdif | 60 MHz | 53 of 53 runs, 159 windows | declined | - | - | fail | declined | - | - | 159 of 159 runs, 0 of 0 trials, 14.3M cycles, equal |
| miller | 60 MHz | 68 of 68 runs, 68 windows | learned | 166 | 3 of 3 | **pass** | declined | **accepted** | rejected | 77 of 77 runs, 3 of 3 trials, 6.0M cycles, equal |
| morse | 50 kHz | 47 of 47 runs, 47 windows | declined | - | - | fail | declined | - | - | 47 of 47 runs, 0 of 0 trials, 7.1M cycles, equal |
| lfast | 60 MHz | 85 of 85 runs, 85 windows | learned | 52 | 3 of 3 | **pass** | declined | **accepted** | rejected | 94 of 94 runs, 3 of 3 trials, 2.5M cycles, equal |
| t55xx | 8 MHz | 25 of 25 runs, 150 windows | declined | - | - | fail | declined | - | - | 142 of 150 runs, 0 of 0 trials, 18.6M cycles, equal |

**8 of 20 pass.**

**arm_etmv3**: fail

- The learner declined: 1 bit(s) sent from cycle 89102 on are no linear function of the message bits and no sum of bytes that I could identify (a table, a count or a code I do not model); or, read another way: the recordings agree to the cycle: nothing to fit; or, read another way: 5 message bits act on the same stretch of the wave (from change 79 on): more than 3 bits that pick a shape together are not modelled

**ssi32**: pass


**tlc5620**: fail

- The learner declined: no program reproduced the recordings: the program's changes are up to 456 cycles away from the recorded ones; the program's changes are up to 438 cycles away from the recorded ones; or, read another way: the recordings do not show the same sequence of pulse trains and changes; or, read another way: the recordings agree to the cycle: nothing to fit

**dcf77**: fail

- No verdict file: a job of this protocol failed or ran out of time. Counted as a fail.

**lin**: pass


**jtag_ejtag**: pass

- Wrong-program control: the program with its first inbox byte complemented still passed (the changed-message control was rejected, so that byte is one the format does not send).

**sbus_futaba**: fail

- The learner declined: no program reproduced the recordings: the program has 287 words, the tile holds 256; the program has 305 words, the tile holds 256; the program has 271 words, the tile holds 256; the program has 434 words, the tile holds 256; out of registers (wanted one for a check field); the program has 436 words, the tile holds 256; the program has 281 words, the tile holds 256; the program has 292 words, t...

**sipi**: fail

- The learner declined: the message bytes given with the recordings do not explain how the recordings differ: 119 of the 119 places where the wave varies follow no message bit, parity or CRC (wrong labels, or a code that is looked up in a table); or, read another way: 16 bit(s) sent from cycle 2000 on depend on several message bits at once and are no parity, XOR of bytes or CRC that I could identify; or, read another ...

**graycode**: fail

- The learner declined: the message bytes given with the recordings do not explain how the recordings differ: 1082 of the 1092 places where the wave varies follow no message bit, parity or CRC (wrong labels, or a code that is looked up in a table); or, read another way: the recordings do not show the same sequence of pulse trains and changes; or, read another way: the recordings agree to the cycle: nothing to fit

**ir_rc6**: pass


**ir_nec**: fail

- The learner declined: 16 of 45 runs do not fit the capture memory (about 3748 changes of the watched pins a run; the file holds 29 run(s) of one message and 0 of several, the longest with 2052 changes); from the runs that are there: 1 bit(s) sent from cycle 16938 on are no linear function of the message bits and no sum of bytes that I could identify (a table, a count or a code I do not model); or, read another way: ...

**am230x**: pass

- Wrong-program control: the program with its first inbox byte complemented still passed (the changed-message control was rejected, so that byte is one the format does not send).

**em4305**: fail

- The learner declined: no recordings: no run fits the capture memory

**dmx512**: pass

- Wrong-program control: the program with its first inbox byte complemented still passed (the changed-message control was rejected, so that byte is one the format does not send).

**rc_encode**: fail

- The learner declined: no program reproduced the recordings: out of registers (wanted one for a check field); out of registers (wanted one for message byte 0, used again later); or, read another way: 1 bit(s) sent from cycle 636 on are no linear function of the message bits and no sum of bytes that I could identify (a table, a count or a code I do not model); or, read another way: the recordings agree to the cycle: n...

**spdif**: fail

- The learner declined: the first message of a back-to-back recording does not look like the same message alone; or, read another way: 30 bit(s) sent from cycle 10626 on are no linear function of the message bits and no sum of bytes that I could identify (a table, a count or a code I do not model); or, read another way: the recordings do not show the same sequence of pulse trains and changes

**miller**: pass

- Wrong-program control: the program with its first inbox byte complemented still passed (the changed-message control was rejected, so that byte is one the format does not send).

**morse**: fail

- The learner declined: the message bytes given with the recordings do not explain how the recordings differ: 1146 of the 1255 places where the wave varies follow no message bit, parity or CRC (wrong labels, or a code that is looked up in a table); or, read another way: the message bytes given with the recordings do not explain how the recordings differ: 818 of the 897 places where the wave varies follow no message bi...

**lfast**: pass

- Wrong-program control: the program with its first inbox byte complemented still passed (the changed-message control was rejected, so that byte is one the format does not send).

**t55xx**: fail

- 3 of the trials' messages were also among the training messages.
- The learner declined: the message bytes given with the recordings do not explain how the recordings differ: 11 of the 16 places where the wave varies follow no message bit, parity or CRC (wrong labels, or a code that is looked up in a table); or, read another way: the message bytes given with the recordings do not explain how the recordings differ: 374 of the 466 places where the wave varies follow no message bit, p...

Columns: *Recorded*, the runs that fit the capture memory of those
planned and the capture windows they took; *Words*, the learned
program's size on the 256-word tile; *Trials*, the three checks of
section 7 with fresh messages; *On the RTL*, how many runs of each
protocol were replayed into the RTL and whether every pad matched the
model in every cycle.

**The controls.**
- Shuffled labels: declined on all 19 protocols the learner ran on.
- Changed message: the judge rejected all 8 passing programs, in all
  three trials.
- Wrong program (as registered): rejected on ssi32, lin and ir_rc6;
  accepted on am230x, dmx512, jtag_ejtag, lfast and miller. In each of
  those five the first inbox byte does not reach the wire (their learned
  descriptions begin with byte 1 or later), so complementing it changes
  nothing a judge can see. This is the weakness found on the
  development protocols before the run (10a), and the reason the
  changed-message control was added.
- The RTL: all 60 replay jobs (20 protocols, three each) found the RTL
  equal to the model on every pad in every cycle replayed.

### What was learned

Plain summaries of the learner's own descriptions (each is in
`docs/learn_run.json`, field `description`).

- **ssi32** (8 MHz, three pins, 92 words): a clocked serial frame. One
  pin is a select pulse, one a clock of 40-cycle pulses, and the third
  carries the data, set 46 cycles after each clock pulse begins,
  most significant bit first; the fixed parts of the frame are copied.
- **lin** (2 MHz, one pin, 110 words): frames of a start bit, eight
  data bits least significant first and a stop bit at 19,231 bit/s,
  after a fixed break. A 6-bit identifier carries two parity bits, one
  of them inverted, and the frame ends with a check byte that the
  learner found as the complement of the sum of the identifier and the
  data bytes with every carry added back in.
- **jtag_ejtag** (60 MHz, three pins, 213 words): a clock pin, a pin
  whose changes never depend on the message, and a data pin set just
  after each clock edge, least significant bit first, with long fixed
  stretches copied as they are.
- **ir_rc6** (10.8 MHz, two pins, 98 words): one pin holds a level per
  bit, and the other sends that level as bursts of a 36 kHz carrier,
  one bit every 9,600 cycles, most significant bit first, after a
  fixed leader.
- **am230x** (2 MHz, one open-drain pin, 49 words): a fixed start
  sequence, then 40 bits most significant first by pulse width (high
  for 54 or 140 cycles), the last eight a check byte that the learner
  found as the sum, modulo 256, of message bytes 1 to 4.
- **dmx512** (12 MHz, one pin, 44 words): a break and a mark, then
  slots of a start bit, eight data bits least significant first and
  two stop bits at 250 kbit/s. Message bytes 0 and 1 never reach the
  wire, and the description says so.
- **miller** (60 MHz, one pin, 166 words): a code with memory of the
  bit before (whether the pin changes at the start of a bit depends on
  that bit and the one before it), least significant bit first, with
  a parity bit after each byte.
- **lfast** (60 MHz, one pin, 52 words): a fixed header, then the
  message bytes most significant bit first at 5 Mbit/s (12 cycles a
  bit).

### The failures

What the learner said, and, read after the run from the case files
(which the learner never saw), the cause.

| Protocol | What the learner said | The cause |
|---|---|---|
| arm_etmv3 | declined: one bit is no function of the message it models, and five message bits pick a shape together | a trace stream: packets whose form depends on the values (four commands of different shapes in one message). Packetising, which section 9 expected to fail |
| tlc5620 | declined: its best program was up to 456 cycles off the recordings | four pins and five DAC writes a run: timing between changes that the learner could not tie to the message |
| dcf77 | no verdict (GitHub failed the job before the learner ran) | default 29; the supplement below |
| sbus_futaba | declined: every program it could build had 258 to 436 words; the tile holds 256 | it explained the frame and could not fit it: seven 11-bit channel values packed across bytes |
| sipi | declined: 16 bits depend on several message bits and are no parity, XOR or CRC it could identify | a 16-bit check field that its search did not find |
| graycode | declined: 1,082 of 1,092 places where the wave varies follow no message bit | each byte is a move, sent on two pins as that many steps: the length of the wave depends on the value, which no reading of the learner models |
| ir_nec | declined: 16 of 45 runs did not fit the capture memory, and from the rest one bit was not explained | a 38 kHz carrier filling the capture memory (section 11b); with too few runs, it could not finish |
| em4305 | declined: no run fits the capture memory | an RFID carrier: none of the 53 planned runs fit in 8 windows |
| rc_encode | declined: out of registers | trit codes, two bits a symbol and three symbol shapes: the program it built needed more registers than a thread has |
| spdif | declined: the first message of a back-to-back recording does not look like that message alone | the wave of a frame depends on the frames sent before it in the same run; one-message recordings cannot show that state |
| morse | declined: 1,146 of 1,255 varying places follow no message bit (a code looked up in a table) | a table code: section 11b says it is out of reach |
| t55xx | declined: a pulse train has more than two lengths | a reader-to-tag code whose pulse lengths and gaps vary beyond two values |

Grouped as 11b grouped them: three failed for **what the chip hears**
(ir_nec, em4305: a carrier filling the capture memory; spdif: state
across messages); five for **what it can hear but not explain**
(arm_etmv3, graycode, morse, t55xx, sipi); three for **what it can
explain but not send** (sbus_futaba: program size; rc_encode:
registers; tlc5620: timing it could not place); and one for the
infrastructure (dcf77). No drawn protocol failed in a way section 11b
did not describe, and no learned program was wrong: every learned
program passed.

### Disclosures, beside the results

- **The morse slip** (default 23): the first design's writer saw the
  layout of the morse case on another agent's command line. morse was
  declined as a table code, so the slip had nothing to act on.
- **gray and graycode** (default 24): the XOR-field reading was added
  after the draw on a made-up speaker named `gray`. graycode was
  declined, for a reason unrelated to that reading (the wave's length
  depends on the value).
- **What the writers knew of the 20** (default 23): the names, and,
  through this session's briefs, that a message can be 16 bytes long.
  Neither the writers nor this session opened a drawn protocol's
  firmware, judge, fact sheet or case file before the run; the case
  files' summaries above were read after it.
- **The model change** (default 26): the learner was written on Claude
  Fable 5.2; the last merge, the freeze, the run and these results were
  done on Claude Opus 5.5.
- **Repairs after the last check** (default 27): one, wiegand's crash
  in the bit-stuffing finder; **the pipeline repair before the run**
  (default 28): the recording job's decoders. Neither touched a drawn
  protocol.
- **dcf77** (default 29): counted as a fail; the supplement below does
  not change the count.

### Supplement: dcf77

Its two failed jobs were run again once in the same run (attempt 2,
same commit, same recordings; default 29). The learner learned a
program of 206 words: pulse-width coding at the 2 kHz clock (a low
pulse of 200 or 400 cycles at the start of each 2,000-cycle second),
least significant bit first. It passed **2 of 3 trials, so dcf77 fails
either way**: in the first trial bit 58, the date's parity bit, came
out wrong (`Date parity: INVALID!`), and the program's last change was
200 cycles later than the speaker's. In the other two, every change of
every pin matched the speaker's to the cycle. The shuffled labels were
declined. The count stays **8 of 20**.

## 11b. What the frozen learner cannot learn, and why

Written after the freeze and before the run of the 20, from the
development work (the family subagents' reports, the regression over
uart, 98 made-up speakers and the 38 development protocols, and the
kept-back check). Each item says what the learner does when it meets
it: it declines with a reason, or, where marked, it may send a wrong
program.

**What it hears.** Only what the capture engine records: up to four
pins, a change at most every cycle with 12-bit gaps, 511 entries a
window, 8 windows a run (about 3,700 changes). A run that needs more is
absent from the recordings. Carrier codes (a burst of a 30 to 60 kHz
carrier for every pulse) fill the memory fastest: where too few runs
fit, the learner declines and says how many were missing; where single
messages fit but no back-to-back run does, it does not know the pause
between messages and takes a default, which can be too short for the
judge (a wrong program is possible here, and the description says the
pause is a guess).

**What it can hear but not explain.**
- Anything that depends on earlier messages: a toggle bit, a counter,
  a sequence number. Each recording is one message (or a few) from
  reset, so state across messages is not visible; declined.
- A bit that depends on more than an affine function of the message
  bits, outside the shapes it knows: parity, XOR of bytes, sums with
  carry and Fletcher pairs, CRCs of 3 to 32 bits found by polynomial
  search, and a last-resort XOR of masked, shifted bytes. Any other
  arithmetic (binary to BCD, multiplication, a hash, scrambling with a
  long register) is declined as "no function of the message bits".
- Table codes: a symbol is learned when one or two bits pick one of a
  few fixed pieces of wave. Where three or more bits pick a piece
  together, the 37 training runs do not show every value, so it
  declines; byte-wide tables (Morse's alphabet, 4b/5b, 8b/10b) are far
  out of reach.
- Bit stuffing on more than one pin, with runs longer than 8, or with
  no end mark; and a code with memory over more than the one bit
  before.
- Timing that moves inside a message with the data, other than a
  pause after a fixed beginning or a length that is a number from the
  message: the program sends the middle time and says so; a judge that
  checks that time to the cycle fails it.
- Anything the firmware tells its host and not the wire: a status byte
  in the outbox, a reply to a read. A listener cannot hear it; the
  program sends the wave and fails such a judge (ltc26x7, pjdl).

**What it can explain but not send.**
- A program over 256 words: long frames with irregular framing, a
  frame sent more than once with more than 10 bytes (the inbox is read
  once and the threads share no memory).
- More than about nine registers' worth of live values (two wide CRCs
  at once, a frame repeated with its fields).
- Pins that change together while another watched pin carries a data
  bit, or a group of changes on uo pins: written 2 cycles apart.
- A unit of time of about 25 cycles or less from a source on its own
  clock with a cycle of wobble.

**What the controls show and do not show.** Shuffled labels were
declined on every development protocol and made-up speaker tried. The
wrong-program control (complement the first inbox byte) cannot tell a
wrong program from a byte the format never sends; the changed-message
control (flip one bit of one message) is the stronger check and
rejected every passing development program.

## 12. Log and defaults taken

Ahan is not asked anything during this task; each choice made for him
is listed here.

1. The label of a recording is the bytes given to the speaker's inbox:
   what someone operating the device controls.
2. A message keeps the shape of the judge's RTL case; only its data
   bytes vary (section 6). A learned program is therefore a program for
   that message shape, not for every command the firmware has.
3. One chip clock per protocol, the judge's `RTL_CLK_HZ`.
4. Speaker on tile 1, listener tile 0 (511 entries), check on tile 2
   (256 words): the learned program must fit the small tile.
5. The golden model makes every run and the RTL replays it pad for pad
   on GitHub; the Mac runs no long RTL simulation.
6. The learner may use the chip's assembler and single-tile simulator:
   they describe the chip, not a protocol.
7. A pass needs three trials of three.
8. The round is one hour after the push, the practice of
   docs/GL_SDF.md.
9. `WORKLOG.md` and `docs/HANDOFF.md` are not edited on this branch
   (other sessions write them on master); this page's Progress table
   and this log take their place.
10. The learner's writer is told to open no protocol's source at all,
    development protocols included: it sees their recordings, the
    judge's verdict text and the difference from the speaker's waveform
    (`learn_rig.py twin`). Stricter than section 2 requires.
11. The rig is the chip as built: `MEM512=1` (tile 0 with 512 words,
    tiles 1 and 2 with 256), in the model and in the RTL build.
12. Addition from Ahan, 2026-12-24 (after the draw): more parallel
    effort. Two learner designs are written in parallel by subagents
    that do not see each other's work (separate worktrees); both are
    scored on development protocols, the better one is carried forward
    and may take ideas from the other; then one subagent per family of
    wire format extends it. The pre-registration is unchanged: the 20
    are run once, by the final learner only.
13. Development recordings are made with `learn_rig.py record --quick`
    (one tile's pads, no capture engine; a test checks it gives the
    capture engine's edges), to spare the shared Mac. The run of the 20
    uses the capture engine, as sections 5 and 7 say.
14. `learn_rig.py accept` may run on a drawn protocol before the run:
    it puts the speaker's own firmware in front of its judge, keeps no
    recording and involves no learner. Every other command refuses the
    20 outside the run.
15. Development is split in two. The learners' writers work on `dali`
    and the first six development protocols in the draw's order (sdq,
    flexray, x2444m, arm_itm, tdm_audio, rgb_led_spi). The next twelve
    (adns5020, i2s, enc28j60, stepper_motor, arm_tpiu, sae_j1850_vpw,
    em4100, sda2506, ltc26x7, st7735, pjdl, sdcard_sd) are held out:
    the two designs are scored on them, by a script the writers do not
    run, and the better one is carried forward. After that choice the
    twelve become ordinary development protocols.
16. The case files of the drawn protocols and of the held-out twelve
    live on branch `learn-cases`, in a worktree the learners' writers
    do not work in, and join `learn` when the learner is frozen. Ten
    drawn case files sat in the first writer's checkout for about ten
    minutes (05:40 to 05:50 UTC on the 24th) before this was set up;
    that writer's instructions forbid opening any case file but its own
    made-up ones.
17. Case-file decisions taken by their writers and kept: a message is
    the whole inbox (N = 1) where the judge's case sends items of
    different shapes; bytes the judge cannot see on the wire are fixed;
    value ranges follow the judge's own generator where it restricts
    them. Each file's docstring says what was fixed and why.
18. The 38 development protocols are used in three groups: 15 open
    to the learners' writers (dali, the first six in the draw's order,
    and qi, midi, caliper, ad5626, ltc242x, dsi, ook_oregon, mlx90614);
    12 held out to choose between the two designs (default 15); and
    the last 11 in the draw's order (xy2_100, wiegand, ir_rc5,
    jtag_stm32, cec, ook, max72xx, pjon, ir_sirc, adf435x, mrf24j40)
    kept back as a last check of the final learner before it is
    frozen.
19. dcf77's case file runs for the judge's own `run_cycles()` (62.62 s
    of line time), not `rtl_case()`'s 60.42 s, which ends before a late
    last mark; the judge's check is unchanged.
20. A push that starts the `learn` workflow also starts the
    repository's workflows that run on every push (check, docs, test,
    sigrok, protocols, and four that skip themselves). Their results
    are read and noted in the log.
21. GitHub's runners are shared with the other sessions, so each
    matrix of the `learn` workflow takes at most 8 jobs at a time (10
    for `[learn-accept]`), and the RTL replay gets 3600 s for each of a
    protocol's three shards in the run (300 s in development runs):
    trials first, then the controls' runs, then the recordings, as far
    as the time goes (section 7). The table says how many runs were
    replayed.
22. The second phase of the learner (Ahan's addition): six subagents,
    each in its own worktree and branch cut from 2fd126a, each
    extending the chosen design for one family: start and stop bits
    (with the bench's input, a source on its own clock); pulse width
    and distance; Manchester and other two-level codes; data clocked by
    a second pin; parity, checksum and CRC; and, as the sixth, program
    size and registers, which every family shares. Rule for all of
    them: a new capability is first shown on a made-up speaker of the
    agent's own, and only then confirmed on a development protocol;
    nothing may be keyed on a protocol's name or on one recording set.
    They work on the 27 development protocols of groups one and two
    (default 18) through the rig only.
23. What the learner's writers know about the 20. The names of the 20
    are in section 10, which every writer reads, and the names of
    well-known line codes say something to anyone. Beyond that: the
    family briefs were written by this session, which had read the
    case-file writers' reports on the 20 (the size and shape of each
    message, not the wire format). The briefs name families and
    made-up examples from general knowledge of line codes (carrier
    codes of 36 to 40 kHz, codes with memory, small symbol tables,
    wide CRCs); they give nothing from those reports except that a
    message can be 16 bytes long. The first design's writer reported
    two slips: a directory listing showed it the case files' names
    (none was opened), and a process listing showed it another agent's
    command line with the layout of the `morse` case. The learner has
    no means of sending a table code, so that knowledge has nothing to
    act on; if `morse` passes, this note is the first thing to read.
    The family agents are told not to list other processes.
24. A hypothesis that a drawn name suggested. The check-field
    subagent added a last-resort reading (a field of up to 16 bits
    that is an XOR of masked, shifted message bytes, tried only when
    no structured field fits) and showed it on a made-up speaker it
    named `gray`. `graycode` is one of the 20, and section 10 is open
    to every writer, so the name very likely suggested the reading.
    The agent saw no recording, source or judge of that protocol, and
    the reading is general (any such XOR, not one code); it stays in
    the learner. If `graycode` passes, this note is to be read beside
    the result: the result then shows that the learner can find such a
    field in recordings, not that nobody thought of it beforehand.
25. Faults found in this task's own tests are logged here, not in
    `docs/BUGS.md`: that file is numbered and appended to by the other
    sessions on their branches, and a row added on this branch would
    collide with theirs. The rows, ready to be carried over by whoever
    merges this branch:
    - 2026-12-24, `tools/test_learn_rig.py`: two tests ran the uart
      judge, which needs sigrok, without the skip mark; the `check`
      workflow, which has no sigrok, failed on 84f40c1 and a54ebad.
      Found by reading the workflow. Covered by the skip mark (checked
      with sigrok hidden).
    - 2026-12-24, `test/test_learn.py`: the RTL replay ran many runs
      in one simulator without clearing the tiles' memories, while the
      model starts every run from zero memory. When the host's last
      capture read fetched one word past what it asked for (SEMANTICS
      10.4) and an earlier run had left an entry in that word, MISO
      differed for four cycles that no host samples (stepper_motor,
      development run 51571695668, `rec_0027.json.gz cycle 40628`).
      The same fault as BUGS 189, in a new test. Neither the RTL nor
      the model is at fault, and a host sees the same bytes. Found by
      the replay itself; diagnosed by a subagent that reproduced it
      with two files and removed it by zeroing the memory. Covered:
      `replay` now zeroes every tile's memory before each run
      (checked: the two files that reproduced it now replay equal, no
      cycle with MISO undefined).
26. The model. Until 13:30 UTC on 24 December this session and every
    subagent of it ran on Claude Fable 5.2. Its usage limit for that
    model was then reached (it resets on 27 December), and Ahan switched
    the session to Claude Opus 5.5; from then on this session and its
    subagents run on Opus 5.5, at most two subagents at a time. What
    each model did: the pre-registration, the draw, the rig, both
    learner designs, the case files, the six families of the learner,
    the bench and the playground box and five of the six merges were
    written on Fable; the completion of the program-size merge, the
    last check, the freeze, the run of the 20 and the results onward
    are done on Opus. The learner's design does not depend on the
    model; the experiment's blindness rules apply unchanged.
27. The last check on the 11 kept-back protocols (default 18) was run
    on the merged learner (SHA-256 0f5a4614...) once: **6 of 11**
    (ir_rc5, jtag_stm32, cec, ook, max72xx, mrf24j40 pass; xy2_100,
    pjon, ir_sirc, adf435x declined; wiegand crashed inside the
    learner). The crash was a fault of the bit-stuffing finder: a pin
    that made no change in one recording made it index an empty list,
    and the fault ended every reading, not only that one. It was fixed
    (the finder's faults now end only that finder) with a test on
    made-up recordings that fails before the fix and passes after it;
    nothing else changed. With the fix the kept-back check gives **7 of
    11** (wiegand passes) and the development material nothing worse.
    The kept-back group is therefore not untouched for wiegand: the
    fix was found there. The rule taken: after the last check only a
    fault that stops the learner (an exception) is repaired, no
    capability is added, and every such repair is listed here. The
    first figure, 6 of 11 (55%), is the best estimate this experiment
    has of how the frozen learner does on protocols it was not
    developed on; the prediction of section 9 (5 of 20) is unchanged.
28. A rehearsal before the run. The run of the 20 is made once, and
    its pipeline (record, isolated learner, check, controls, RTL
    replay) had been run on GitHub only with an earlier learner. So
    the frozen learner is first run on GitHub on the 38 development
    protocols (`[learn-dev]`) and its results compared with this
    Mac's; then the 20 (`[learn-run]`). The rehearsal touches no drawn
    protocol and changes nothing in the learner: if it finds a fault in
    the pipeline, the pipeline is fixed and the reason written here; if
    it finds a fault in the learner, the learner stays as frozen.
29. A job that GitHub failed before the learner ran. In the run of the
    20, the learner's job for dcf77 stopped after 45 s because GitHub
    could not list the run's artifacts (`Failed to ListArtifacts: ...
    ECONNRESET`), before the recordings reached it; its check job then
    found no learned program. The recording and the RTL replay of the
    recordings were made. By section 10a such a protocol is a fail with
    the reason, and so it is counted: **the registered result is the
    one in section 11, with dcf77 a fail**. The learner never ran on
    dcf77, so running its two jobs again is not a second run of the
    learner on it: after this entry is pushed, the failed jobs of the
    same run (same commit, same recordings) are run again once with
    `gh run rerun --failed`, and the outcome is reported beside the
    registered result as a supplement that does not change the count.

Log:

- 2026-12-24 04:08:23 UTC (GitHub's activity record): ab4b73b pushed,
  sections 1 to 9, 1 h 21 min 37 s before the round's start. At 04:29
  UTC both relays answered round 35095612 with an empty body (not yet
  published); the same fetch on round 35071012 returned the value
  docs/GL_SDF.md records.
- 04:22 and 04:29 UTC: the rig, its tests, the RTL replay and the
  workflow pushed (22ed249, ab88d21). ab88d21's message says the
  workflow file parses; that was checked only after the commit (Ruby's
  YAML reader: six jobs), not before it.
- 05:30:25 UTC: the round fetched, the draw recorded (328d894).
- 05:40 to 06:05 UTC: case files for all 58 protocols, written by six
  subagents from the judges and accepted on this Mac (branches `learn`
  and `learn-cases`).
- 05:54 UTC: first score of one design's snapshot on six held-out
  development protocols: 3 of 6 (adns5020, arm_tpiu, sae_j1850_vpw
  pass; i2s, enc28j60, stepper_motor declined). Not told to either
  writer.
- 05:58 UTC: first run of the `learn` workflow (4932db8, run
  51521890752) on dali, sdq, flexray, x2444m, arm_itm, tdm_audio,
  rgb_led_spi with that snapshot: recordings through the capture
  engine, the learner in a job with no checkout, 6 of 7 pass (flexray
  declined: its 24-bit CRC is found but the program cannot compute
  it), shuffled labels declined on all seven, wrong-program control
  passing on three (section 10a).
- 06:22 UTC: review fixes and the changed-message control (84f40c1),
  second development run started.

- 06:35 UTC: score of both designs' snapshots on the 12 held-out
  development protocols: 4 of 12 and 3 of 12, five between them. Two
  of the failures are programs whose waveform is right but whose judge
  also wants a status byte the firmware reports to the host, which a
  listener cannot hear. Not told to either writer. Both asked to hand
  in.
- 06:40 UTC: the RTL replay of the first development run on GitHub: 17
  of 21 jobs done, every pad equal. The second development run
  (51526046513) cancelled while still queued, to leave runners to the
  other sessions; default 21.
- 06:45 to 07:10 UTC: both designs handed in. Their writers' own
  tables on the 15 open development protocols: 13 of 15 (first design,
  3,214 lines) and 11 of 15 (second, 2,660 lines, on branch `learn-b`).
- 07:20 UTC: both scored by this session on the 12 held-out
  development protocols, three-tile model, three trials each: first
  design 5 of 12 (adns5020, arm_tpiu, sae_j1850_vpw, sda2506, st7735),
  second 3 of 12 (adns5020, arm_tpiu, sda2506). The first is carried
  forward. Nothing of the second passes that the first does not, so no
  second path is kept; its file stays readable to the next writers for
  ideas. Of the first design's seven failures, two (ltc26x7, pjdl) are
  programs whose pins match the speaker's exactly: the judge also
  wants a status byte that the firmware reports to the host, and a
  listener cannot hear that.
- 07:10 UTC: the first development run on GitHub (51521890752)
  finished: 6 of 7, and the RTL replay equal on every pad for all
  seven (rgb_led_spi: 67 of 99 runs in the time given, the three
  trials among them). The other workflows that push started: test,
  docs, sigrok, protocols, latency, timing_proof, rx_tolerance
  success; gl_catalogue skipped.
- 07:34 UTC: baseline of the chosen design on all development
  material with the fast check (`tools/learn_regress.py`): 18 of the
  27 development protocols, 14 of 16 made-up speakers and uart. Six
  family subagents started (default 22).
- 11:03 UTC: the six family subagents were stopped part-way by a usage
  limit of this session's account some time after 07:40 and resumed at
  11:03 from their worktrees (commits and uncommitted work kept); the
  hand-in time given to them is 14:00 UTC.
- 11:04 UTC: the acceptance of every case file on GitHub
  (51526300064, branch `learn-cases`, commit a54ebad): 58 of 58
  accepted, the 20 drawn among them.
- 11:05 UTC: the `check` workflow failed on two pushes of mine
  (84f40c1 on `learn`, a54ebad on `learn-cases`): one test of
  `tools/test_learn_rig.py`,
  `test_wrong_program_control_that_cannot_be_made`, runs the uart
  judge, which needs sigrok, and that workflow has none. A fault in my
  test, not in the chip or the rig: all other 2,389 tests of that run
  passed. That test and `test_quick_check_equals_the_rig` now skip
  where sigrok is missing, as `test_uart_case_accepted_and_checked`
  already did (checked with sigrok hidden: 3 skipped; with sigrok: 2
  passed). `check` succeeded on 4932db8, before that test existed; the
  next push that starts workflows shows whether it is green again. All
  other workflows of those pushes succeeded (sigrok, protocols,
  poison, test, docs, latency, timing_proof, rx_tolerance;
  gl_catalogue skipped), except the `learn` run of 84f40c1 that I
  cancelled.
- 11:06 UTC: a development run started on GitHub (51571695668, commit
  0ea17ea): the chosen design as handed in, on the 27 development
  protocols; the first run of the learn job in its final form (no
  checkout, no network, empty environment) and of the changed-message
  control. (The three entries above were first written with times a
  few minutes ahead of the clock; corrected here.)
- 11:10 and 11:15 UTC: two family subagents handed in: start and stop
  bits with the bench input (branch `learn-f1`) and check fields
  (`learn-f5`). Merged in a separate worktree (branch `learn-int`):
  the learner's 104 tests pass, and the regression table on all
  development material gives 59 of 68 with nothing worse than the
  baseline; of the 27 development protocols 20 pass now (new: flexray
  with its 24-bit CRC, em4100).
- 11:40 to 12:00 UTC: three more family subagents handed in: pulse
  width and distance (`learn-f2`), data clocked by a second pin
  (`learn-f4`), program size and registers (`learn-f6`). The first two
  are merged with the earlier two on `learn-int` (five conflicts in the
  learner, each resolved by keeping both sides; one test of the serial
  family given a wider bound, a quarter of a bit, because its speaker
  with data-dependent character starts is now learned as a wave with
  stated wobble where it was declined). On that merge: the learner's
  173 tests pass; regression 100 of 107 on all development material,
  nothing worse than before; 23 of the 27 development protocols pass
  (new since the baseline: flexray, em4100, stepper_motor, i2s,
  sdcard_sd). The program-size branch changes the same back-end
  functions as the others, so its own writer merges it, in a separate
  worktree (branch `learn-m`). The two-level-codes subagent is still
  at work.
- 12:05 UTC: the development run 51571695668 so far: record, learn
  and check succeeded for all 27 protocols, so the learn job in its
  final form (no checkout, no network, empty environment) works on
  GitHub. One RTL replay job failed: in one recording window of
  stepper_motor the model and the RTL differ on uo[0], the host's
  MISO, for the last cycles of the last host transaction
  (`rec_0027.json.gz cycle 40628 of 40637: uo_out model=00
  RTL=00000001`). A subagent is finding the cause (it reads and
  simulates; it changes neither the model nor the RTL). Nothing is
  concluded yet.
- 12:15 UTC: the sixth family subagent handed in (two-level codes:
  codes with memory, pieces of wave picked by one or two bits, block
  codes, bit stuffing; branch `learn-f3`); merged on `learn-int` with
  the other four (197 learner tests pass). The program-size branch's
  writer is merging its branch with those five on `learn-m`.
- 12:30 UTC: the MISO difference of the development run explained: a
  fault of the replay test, not of the chip or the model (default 25,
  second row). `test/test_learn.py` now zeroes every tile's memory
  before each run.
- 13:30 UTC: the program-size subagent stopped at the session's usage
  limit for Claude Fable 5.2 in the middle of its merge; the session
  continues on Claude Opus 5.5 (default 26).
- 13:56 UTC: all unpushed work pushed: branches `learn-int` (the
  five-family merge), `learn-m` (the unfinished program-size merge,
  committed as left and marked unverified), `learn-f1` to `learn-f6`,
  and the leftover files of the worktrees of `learn-b`, `learn-bench`
  and `learn-play` (copies of committed files and a snapshot of the
  first design). Every head carries `[skip ci]`; no workflow started.
- 13:55 UTC: regression of the five-family merge with fresh
  recordings: 110 of 118, nothing worse than the four-family merge.
- 14:10 UTC: the development run 51571695668 finished (the first
  design as handed in, on the 27 development protocols, on GitHub):
  18 of 27 pass, the same as on this Mac with Python 3.9 (GitHub runs
  the learner on 3.12); shuffled labels declined on all 27; the
  changed-message control rejected every program; the wrong-program
  control was accepted on 10 of the 18 passes, each with the note that
  the first inbox byte is one the format does not send. RTL: 80 of 81
  replay jobs equal on every pad, the 81st the replay-test fault of
  default 25 (fixed since). The workflow is marked failed for that job.
- 14:05 UTC: the program-size merge completed by this session (the
  subagent's resolution kept; one more conflict, with the two-level
  family, resolved): branch `learn-m`, all six families. 221 learner
  tests pass. Regression with fresh recordings: 120 of 126, nothing
  worse than the five-family merge, enc28j60 and ook_oregon newly
  passing; 25 of the 27 development protocols pass (the two that fail,
  ltc26x7 and pjdl, send the wave exactly and fail on a status byte
  the judge wants from the outbox). Programs that pass on both are
  7,601 words in all against 10,200; two are larger (i2s 57 to 147
  words, made now by the ordinary path instead of the second thread;
  synth_irpw40 99 to 173). This merge is the candidate to freeze.
- 14:20 to 14:45 UTC: the last check on the 11 kept-back protocols,
  6 of 11; wiegand's crash fixed, 7 of 11 (default 27). The learner
  gives the same program under three different hash seeds on five
  recordings.
- 14:55 UTC: the learner frozen (section 10): `learn-m` and
  `learn-cases` merged into this branch; 257 tests of the rig, the
  bench and the learner pass (1 skipped, the slow bench run); nothing
  under src/, info.yaml or macro/ differs from master.
- 15:05 UTC: the rehearsal started on GitHub (commit e9fa705). The
  bench version rehearsed on the model with the frozen learner:
  `python3 tools/bench_learn.py --dir <dir> model --jitter 2 --seed
  model` ends `model: PASS` (46 words; sigrok read 6 of 6 fresh
  messages from the sampler's recording and from tile 0's capture).
- 15:30 UTC: the rehearsal found a fault in the pipeline: the
  recording job of mrf24j40 (a kept-back development protocol) failed
  at once, because its case file reads a pinned sigrok decoder's name
  tables when it is loaded and the recording job, unlike the accept and
  check jobs, did not fetch the pinned decoders. Fixed in the workflow
  (the recording job now fetches them; default 28: a pipeline fault is
  fixed). To know whether a drawn protocol would have met it, every
  case file was loaded on this Mac with no decoders present (loading
  reads the file's definitions; it makes no recording and runs no
  judge or learner): only mrf24j40 fails. The rest of the rehearsal
  runs on; mrf24j40 is not in its results.
- 19:47 UTC: the rehearsal (run 51609188523, commit e9fa705, the frozen
  learner on the 38 development protocols, run by the run's own jobs
  with `-R dev`) finished in 1 h 54 min. 31 of 37 recorded protocols
  passed, as on this Mac: 25 of 27 of the open and held-out ones (ltc26x7
  and pjdl fail, on the outbox status byte) and 6 of the 10 kept-back
  ones that were recorded (wiegand now passes; xy2_100, pjon, ir_sirc
  and adf435x are declined). mrf24j40 has no verdict: its recording job
  met the pipeline fault logged at 15:30 (it passed on this Mac). On
  every one of the 37, the shuffled labels were declined, the
  changed-message control rejected the learned program, and the RTL
  replay was equal to the model (111 replay jobs). The wrong-program
  control accepted the program on 15 of the 31 passes, as before:
  their first inbox byte does not reach the wire, so complementing it
  changes nothing the judge sees (default 10a; the changed-message
  control is the one that tests these). The pipeline is ready for the
  run, with the recording-job fix. Starting the run of the 20 now.
- 2026-12-26: merged into `master` with the results as written (8 of 20;
  DECISIONS D-111). Nothing in sections 1 to 11 changed. The `learn`
  workflow still runs on the branches `learn` and `learn-cases` alone, and
  the run of the 20 cannot be repeated (`docs/learn_run.json` exists).
