# Learning by listening, on the bench

This page is step 9 of `docs/LEARN.md`. It is one run for the bench
evening (`docs/BENCH.md` section 8), 2026-12-25 or 12-26, after 8.1's
wiring. It takes about 25 minutes. It is separate from the run of the 20
drawn protocols: the signal here is made up for the bench, like the
speakers LEARN.md 10 lets the learner's writers make up, and its result
goes in section 8 below, not in LEARN.md 11.

**Film:** yes. Three shots. The WaveForms window beside the terminal while
you send: one `recorded N of 25` line for each send. The terminal when the
learner prints what it found: the line that names the parity bit, which
nobody told it about. The six `PASS` lines of step 6, then the `FAIL` lines
of step 8.

The Analog Discovery plays a serial signal that Keyer has no program for.
Keyer records each send with tile 0's capture engine, and the learner
writes a Keyer program from those recordings and the bytes that were sent,
with no name, rate or frame given to it. Tile 2 then sends six messages it
has never seen, and sigrok's own decoder, set for the signal the AD3
played, must read them back.

## 1. The signal

Asynchronous serial, **7 data bits, even parity, 2 stop bits, 12,345
baud**, idle high, least significant bit first. One message is two
characters, each 0x00 to 0x7F, sent back to back.

- **Keyer has no program for it.** The chip's serial program, `fw/uart.s`,
  sends 8 data bits, no parity, one stop bit. Not checked here: that no
  other program in `fw/` can be set to this frame. The session that wrote
  this page did not open the rest of `fw/` (LEARN.md 2).
- **The learner is told nothing.** The recordings file holds the clock,
  the pad, two bytes a message and the captures (`tools/bench_learn.py`
  `recordings_file`). The rate, the frame and the parity are in
  `plan.json` and `spoken.json`, which the learner's directory never
  holds (`tools/learn_rig.py` `learn`).
- **sigrok can judge it.** Its `uart` decoder takes `baudrate`,
  `data_bits`, `parity` and `stop_bits` (`sigrok-cli -P uart --show` with
  the pinned decoders). `test_sigrok_judges_the_signal_and_only_it` checks
  that it reads this frame and rejects a wrong parity bit, a wrong data
  bit, a rate 8% off and an 8-bit frame.
- **Why 12,345 baud.** A bit is 81.0 us, 4050.22 cycles of the 50 MHz
  clock: not a whole number, as with any outside source. It is under 4095
  cycles, so a bit costs at most one capture entry. A message is 22 bits,
  1.78 ms; three back to back are 5.35 ms. A capture holds 42 ms (511
  entries, one every 4095 cycles on a quiet line, CAPTURE.md). The AD3
  records the reply at 1 MS/s, 81 samples a bit (FACTS M15).

## 2. Wiring: no wire moves

Everything is 8.1's wiring. The lines this run uses:

| Line | AD3 | Dock | Keyer | In this run |
|---|---|---|---|---|
| the signal | DIO 14 (W12) | J6-6 | ui4 = pin 12 | **the AD3 drives it**; tile 0's capture engine records it |
| the reply | DIO 6 (W3) | breadboard row 40, from J5-8 (W2) | uo5 = pin 21 | tile 2 drives it; the AD3 records it |
| the reply, heard | none | the jumper row 40 to J6-9 (W4) | ui7 = pin 15 | tile 0's capture engine records it |

**8.1 says "the AD3 only listens". For this run that changes for one
line: DIO 14 becomes an AD3 output.** It drives ui4, which is an input of
the FPGA and nothing else:

- `fpga/tangprimer25k/keyer_tangprimer25k.v` declares `input wire [4:0]
  j6_ui` ("ui[3..7]"), and `tangprimer25k.cst` sets `j6_ui[0]` to
  `j6_ui[4]` to `IO_TYPE=LVCMOS33 PULL_MODE=DOWN` with no drive. ui4 is
  `j6_ui[1]`, J6-6. The FPGA never drives it.
- The AD3's DIO lines are 3.3 V LVCMOS, as the FPGA's pins, each behind a
  220 ohm series PTC (FACTS_PROTOCOLS B1).
- Nothing else is on J6-6 (8.1, W12).

So the only way to do harm is to set the Protocol instrument's TX to
another line. DIO 0 to 8 sit on Keyer outputs and DIO 9 to 12 on
bidirectional pins. **Check that TX says DIO 14 before the first send.**
Still never use the AD3's V+ or V- wires.

Do not press the Dock's S2 button during step 5: the FPGA top ORs it into
ui7 (`ui_in = {j6_ui[4] | s2, ...}`).

## 3. Before the run

- [ ] 8.0's three-tile build is loaded: `mcid` says `tiles 3`.
- [ ] 8.1's wiring is in place, with its photo.
- [ ] `tools/wf/keyer_catalogue.dwf3work` exists (8.1, after W15).
- [ ] sigrok and the pinned decoders are installed, as for section 7.

## 4. The steps

`PORT` is the Dock's serial port, as in BENCH 2.3. Every step keeps its
files in `captures/learn/`.

1. **The plan.** Before the evening, or now:
   ```sh
   .venv/bin/python tools/bench_learn.py plan
   ```
   It prints the send list and ends with `plan: 25 recordings, saved to
   .../captures/learn/plan.json`. The same list is in
   `captures/learn/send_list.txt`. The 25 are LEARN.md 5's rule with
   counts a hand can send: one random message, its 14 one-bit changes, 8
   more random messages, and 2 runs of 3 messages back to back.

2. **WaveForms plays.** Open WaveForms. Welcome page > Protocol > UART.
   Set, as in BENCH 3.2 with other values:
   - TX = DIO 14
   - Rate = 12345
   - Bits = 7
   - Parity = Even
   - Stop = 2
   - Polarity = Standard, TXFormat = number, Ending = nothing

   Leave RX as it is. Leave the DIO pull setting at none (7.1). Do not
   open Logic: this step needs no recording by the AD3.
   **Tell me what the Bits, Parity and Stop fields offer** before going
   on. That they offer 7, Even and 2, and that Rate takes 12345, is not
   known from the repo (section 7 below).

3. **Keyer records.**
   ```sh
   .venv/bin/python tools/bench_learn.py --serial PORT --clock 50e6 record
   ```
   It prints `chip: 3 tiles, front end version 2`, then one line for each
   send, for example `send 1 of 25 (base): 0x53 0x2A`. Type exactly those
   numbers in Protocol's TX box and press Send. The tool answers
   `recorded  1 of 25 (base): 14 changes in 1539.1 us, 511 entries` and
   asks for the next. Each line of a run has six numbers: type all six in
   one send.

   The tool leads. It arms tile 0's capture engine on the line's first
   change, then asks, and labels the capture with what it asked for. A
   send that never comes is asked for again after 60 s, so a missed send
   cannot shift the labels. Send each line once and wait for its
   `recorded` line: a second send would be taken for the next message.

   The first send may be answered with `not kept: only 1 change: the line
   was switched, not a message` (the AD3's output coming on): it asks
   again with `send again 1 of 25`.

   **Tell me what the first three `recorded` lines show.** The time is
   from the first change to the last. On the model a single message gave
   1458 to 1620 us and a run of three 5184 us. Longer means WaveForms
   leaves gaps between characters (section 6).

   If you sent the wrong numbers, or sent twice: Ctrl-C, then the same
   command with `record --drop 1` (or `--drop 2`) throws the last
   recordings away and goes on. Ctrl-C
   alone keeps what is recorded, and `record` goes on from there.
   It ends with `record: 25 recordings, ... saved to
   .../captures/learn/recordings.json`.

4. **The learner writes the program.**
   ```sh
   .venv/bin/python tools/bench_learn.py learn
   ```
   It runs `tools/keyerlearn.py` apart, on the recordings file alone, and
   prints the learner's description and then `learner: learned in N s, NN
   words`. **Tell me what it shows**, and these four lines above all:
   - `one unit is 4050.2x cycles, give or take 0.0x (81.00x us, 12345
     units a second)`: the AD3's bit, fitted as a real number over every
     change of every recording. **Tell me the number**: it is the AD3's
     real rate in cycles of the Dock's clock (section 7, item 4).
   - `message byte 0, bits 0 to 6` and `message byte 1, bits 0 to 6`.
   - twice, `the parity (XOR) of 7 message bits`.
   - `their changes lie up to N cycles from the fitted grid), so the
     program was accepted with every change within M cycles of each
     recording`. On the model with edges moved by up to 2 cycles, N was 5
     and M was 9. A bit is 4050 cycles.

   The learner takes the recordings as they are. It brings uo5 to the
   line's idle level in the program's first instruction and starts the
   first message about 4096 cycles (82 us) later; those 4096 cycles are
   the learner's choice, since a triggered recording does not show the
   time before its first change. If it prints `learner: declined`, read
   the reason on that line (section 6).

5. **Keyer speaks.** Quit WaveForms first (it holds the AD3). Then:
   ```sh
   .venv/bin/python tools/bench_learn.py --serial PORT --clock 50e6 speak --ad3
   ```
   It prints the six fresh messages (`message 1: 51 07` and so on: random,
   and none of them was played in step 3). It resets the chip, loads the
   learned program on tile 2 and gives it uo5. Only then does it start
   the AD3's recording, 10 s at 1 MS/s on all sixteen lines
   (`tools/wf_capture.sh`, the catalogue's workspace, as
   `tools/bench_catalogue.py` does), and 8 s later it starts the program.
   It ends with `tile 0 heard N changes on ui7 in 511 entries`, `speak:
   done`, the capture's own lines and `the AD3's recording:
   captures/wf/learn_speak.csv`.

6. **sigrok reads the AD3's recording.**
   ```sh
   .venv/bin/python tools/bench_learn.py compare captures/wf/learn_speak.csv
   ```
   It reads DIO 6 from the export (ten million rows: allow a minute), and
   should print six lines like `message 1: sent 51 07, sigrok read 51 07:
   PASS` and then `PASS: sigrok (uart) read 6 of 6 fresh messages`.
   **Tell me the last line.**

7. **sigrok reads what Keyer heard of itself.**
   ```sh
   .venv/bin/python tools/bench_learn.py compare --heard
   ```
   The same check on tile 0's own capture of ui7 (the jumper), with no
   AD3 in it. It should print the same seven lines.

8. **The control: a wrong program must fail.** Steps 5 and 6 again with
   one instruction added to the program, which complements the first byte
   it takes (LEARN.md 8):
   ```sh
   .venv/bin/python tools/bench_learn.py --serial PORT --clock 50e6 speak --ad3 --wrong
   ```
   ```sh
   .venv/bin/python tools/bench_learn.py compare captures/wf/learn_speak.csv
   ```
   `speak` says `the WRONG program (the control)`. `compare` should print
   six lines ending in `FAIL`, each with the first character read
   complemented (sent `1C 52`, read `63 52`), and end with `FAIL: sigrok
   (uart) read 0 of 6 fresh messages`.

## 5. What was rehearsed on the model

`tools/test_bench_learn.py` runs steps 1 and 3 to 8 as the commands above,
on the Keyer-N golden model with three tiles behind the port
`model:learn`. A line model stands for the AD3: a source on its own clock
that answers each `send` line, 8.1's jumper from uo5 to ui7, and a sampler
that writes a CSV in the form WaveForms exports. Step 2 (the WaveForms
settings) is not rehearsed: nothing here runs WaveForms.

| Step | Test | What it shows on the model |
|---|---|---|
| 1 | `test_plan_is_learn_md_5_with_counts_for_a_hand`, `test_the_signal_is_7e2` | 25 recordings, the 14 one-bit changes, the send list's text; the frame bit by bit |
| 3 | `test_record_keeps_one_labelled_capture_a_planned_message` | every capture is labelled with the message asked for; each equals the source's edges; the file names no rate and no frame |
| 3 | `test_record_asks_again_after_a_switch_on_and_after_a_missed_send` | the output coming on is not kept; a send that does not come is asked for again; the labels stay in step |
| 3 | `test_record_goes_on_from_a_stopped_run` | `record --drop 1` after a stop gives the same file |
| 4 | `test_the_learner_takes_triggered_recordings` | the plain `learn` step on the triggered recordings: learned, both parity bits and the idle level named |
| 5, 6, 7 | `test_keyer_speaks_what_it_learned_and_sigrok_reads_it` | six fresh messages, none of them played before; sigrok reads 6 of 6 from the sampler's CSV and from tile 0's capture |
| 5 | `test_a_second_run_passes_too` | a second `speak --ad3` passes although the first left uo5 high |
| 8 | `test_a_wrong_program_fails_compare` | `speak --wrong` makes both compares say FAIL |
| 6, 7 | `test_compare_fails_when_another_message_was_expected` | one bit changed in one expected message: that message FAILs, the others PASS |
| control | `test_wrong_labels_give_no_program_that_passes` | LEARN.md 8's shuffled labels: the learner declines, or its program fails compare |

The model runs about 10,000 chip cycles a second, so the tests play the
same frame at 500,000 baud (100 cycles a bit) with 20 recordings. The
bench rate is rehearsed in two other ways:

- `test_the_learner_on_recordings_at_the_bench_rate`: recordings at
  12,345 baud computed without the chip (`ideal_recording`, which the
  step-3 test checks against the model's captures), given to the
  learner: six sets, each recording at a phase of its own, every edge
  moved by up to 0, 1, 2 or 3 cycles more. Each must be learned, with the
  unit within 0.15 cycles of 4050.22, both parity bits, and the stated
  tolerance.
- The whole run at 12,345 baud on the model, by hand, about 6 minutes
  (also `KEYER_BENCH_LEARN_SLOW=1` in pytest):
  ```sh
  .venv/bin/python tools/bench_learn.py --dir /tmp/learn_model model --jitter 2
  ```
  Run on 2026-12-24 with `--seed model`, every edge of the source moved
  by up to 2 cycles: the 25 recordings were made (the times of step 3;
  they are, edge for edge, the set `ideal_recording` computes for that
  seed and jitter), the learner wrote a program of 64 words, tile 2
  spoke six fresh messages, and sigrok read 6 of 6 from the sampler's
  CSV at 1 MS/s and from tile 0's capture (75 changes in 191 entries).
  It ended `model: PASS`.

**What the learner makes of the bench's recordings** (`tools/keyerlearn.py`
as extended on 2026-12-24 for a source that is not on the chip's clock):

- **The unit is fitted as a real number.** The changes of one place
  are clustered across the recordings, and one unit is fitted by least
  squares over all of them. For the run above it printed `one unit is
  4050.23 cycles, give or take 0.023 (81.005 us, 12345 units a second),
  fitted over 298 changes in the recordings`. The source's bit was
  4050.223 cycles.
- **The program's error does not grow along a message.** Each change is
  written in the slot (2 cycles) nearest to the fitted grid, and a
  repeat is folded into a loop only while it stays within 2 cycles of
  it. On fresh messages the program's edges were at most 2 cycles from
  the bit grid of their own start bit, in 48 sets of recordings at this
  rate: 18 with a phase of their own only, 30 with edges moved by up to
  1, 2 and 3 cycles more.
- **The idle level is set first.** The program's first instruction puts
  uo5 high; the first message starts about 4096 cycles later.
- **The self-check has a stated tolerance.** The program is run on the
  chip's simulator with every recorded message list and must make the
  same changes, each within the wobble seen plus 4 cycles: `their
  changes lie up to 5 cycles from the fitted grid), so the program was
  accepted with every change within 9 cycles of each recording` for the
  run above, where the largest difference was 6 cycles.

| Recordings ("origin": "trigger", the line idle high) | Result |
|---|---|
| 100 cycles a bit, as the rehearsal records them (they agree to the cycle) | learned, 44 words |
| 12,345 baud (4050.22 cycles a bit), each recording at a phase of its own, 18 sets | learned, 64 words |
| the same, every edge moved by up to 1, 2 or 3 cycles more, 30 sets | learned, 64 words |
| ten other rates from 300 to 1,234,567 baud with edges moved by up to 2 cycles (20 sets), 8O1 with four characters (3), 8E2 with five (3) | learned, 44 to 136 words |
| 2,000,000 baud (25 cycles a bit) with edges moved by 1 cycle, 2 sets | declined (`the message bytes given with the recordings do not explain how the recordings differ`): the wobble is too large a part of a bit for the changes of one place to be told from those of the next |

These sets are computed without the chip (`ideal_recording`), by a
script that is not in the repo; the six of
`test_the_learner_on_recordings_at_the_bench_rate` are.

What the model run does not rehearse: a source that leaves a gap
between two characters. On computed recordings a gap of the same length
in every send is learned (0.004, 0.02, 0.37, 1.5 and 3 bit times after
every character, 20 sets; `test_a_gap_between_characters_on_a_foreign_clock`
in `tools/test_keyerlearn.py` keeps four of them). Where the gap is no
whole number of bits the description says `The wave is in 2 parts`. A
gap that differs from send to send by more than the edges wobble is not
learned: the learner declines.

## 6. What can go wrong

- **`record` prints `send ...` and nothing follows.** The line did not
  change. Check TX = DIO 14 and that Send was pressed. After 60 s it
  prints `send again`. Nothing is lost.
- **`not kept: only 1 change`** on a send that was a real send: the
  capture saw one edge and then a quiet line. Send it again.
- **`not kept: the capture ended while the line was still changing`.**
  The send lasted longer than the capture holds (42 ms). WaveForms is
  leaving gaps between characters. Tell me the `recorded` lines. The way
  out is a plan with one character a message, which needs a change to
  the signal in `tools/bench_learn.py`.
- **A `recorded` line shows a single message longer than 1700 us.** Gaps
  between characters, as above, but short enough to fit. The learner
  takes a gap that is the same in every send and declines when it
  differs from send to send (section 5). Tell me.
- **The wrong numbers were sent, or a line was sent twice.** `record
  --drop 1` (step 3). If it was
  not noticed, the learner most likely declines in step 4: it checks its
  program against every recording. Then `record --restart`.
- **`learn` declines.** Read its last line and send me
  `captures/learn/recordings.json`. The reasons that point at the
  recordings: `the changes wobble between recordings and lie on no
  single grid of a fixed unit` (the AD3 leaves gaps between characters
  that differ from send to send, or its edges move by more than a
  quarter of a bit); `the message bytes given with the recordings do not
  explain how the recordings differ` (a send was not the one asked for:
  `record --restart`).
- **`speak` says `N bytes were still in the inbox`.** The program stopped
  before it had taken every message. Try `speak --count 3`: the runs in
  the recordings are three messages long.
- **`WaveForms is running and holds the AD3: quit it first`** in step 5.
  Quit WaveForms and run the step again.
- **`compare` says `sigrok read nothing`** for every message. The AD3's
  recording missed the reply: WaveForms took more than 8 s to start
  recording. Run step 5 with `--lead 12 --seconds 16`. Check step 7: if
  `--heard` passes, the program is right and only the recording missed it.
- **`compare` fails and `compare --heard` passes**, or the other way
  round. Tell me both outputs. The first points at the AD3's recording,
  the second at tile 0's capture (was S2 pressed?).
- **`no workspace`.** The catalogue's workspace is not saved yet (8.1,
  after W15).

## 7. To check at the bench

None of these is known from the repo. Each is a thing to look at, not a
fact this page relies on without saying so.

1. That Protocol > UART offers Bits = 7, Parity = Even and Stop = 2, and
   takes Rate = 12345. BENCH 3.2 and FACTS M17 show these fields with 8,
   None, 1 and 31250 only. If it cannot make 12,345 baud, `plan --baud N`
   plans for a rate it can make. If it cannot make the frame, the run
   needs another signal.
2. That several numbers typed in one send leave the AD3 back to back,
   with no gap. In 3.2 three bytes were sent at once and decoded; the gap
   was not measured. Step 3's `recorded` lines measure it.
3. When DIO 14 starts to be driven (on opening the instrument, or with
   the first send), and that it idles high. `record` handles both.
4. The rate the AD3 really makes for 12345. The learner's description
   gives the bit in cycles of the Dock's 50 MHz: tell me the number.
5. Whether a WaveForms script can press Send. FACTS M18 documents the
   Script tool's `Logic` object only. Until it is checked, the 25 sends
   are by hand, about 5 minutes. A script would follow the same prompts:
   the tool leads either way.
6. Whether Patterns can load a custom pattern from a file. FACTS_PROTOCOLS
   B2 gives its buffer (32 Ki samples a channel) and nothing on files.
   `plan` writes each recording as samples in
   `captures/learn/patterns/rec_NN.csv` (one line a sample, 12,345
   samples a second, idle high before and after) in case it can: that
   would replace Protocol if item 1 fails.
7. How long `compare` takes on the 10 s export, and its size.
8. That the bridge's round trip lets `speak` arm tile 0 and start tile 2
   close enough together. The line `tile 0 heard N changes on ui7 in 511
   entries` must not say `cut short`.

## 8. Results

For BENCH 8.9's table.

| Run | Date | BUILD | Result | Filmed |
|---|---|---|---|---|
| learn: the bit time the learner found (predicted: about 4050 cycles, 81.0 us) | | | | |
| learn: the program (predicted: learned, about 64 words, both parity bits named, every change within about 10 cycles of each recording) | | | | |
| speak and compare, the AD3's recording (predicted: sigrok reads 6 of 6 fresh messages on DIO 6) | | | | |
| compare `--heard` (predicted: 6 of 6 from tile 0's capture of ui7) | | | | |
| the control, `speak --wrong` (predicted: FAIL, 0 of 6, every first character read complemented) | | | | |

## 9. Choices made for this run

No one was asked; each choice is listed here.

1. **The signal** is serial 7E2 at 12,345 baud (section 1). A second
   signal of another family (a clocked pair from Patterns on DIO 14 and
   15, judged by sigrok's `spi`) is not built: nothing in the repo says
   how Patterns plays a custom pattern. The tool carries the second
   line's pins (ui5 in, uo6 out) but defines and rehearses no two-line
   signal.
2. **The tool leads, the AD3 follows** (step 3). The other scheme, the
   AD3 playing everything with long gaps while the tool re-arms, needs a
   WaveForms script that is not known to exist, and a missed capture
   there shifts every later label.
3. **25 recordings**, not LEARN.md 5's 35 for this message: all 14
   one-bit changes are kept, because each is the only recording that
   moves one bit alone; the random messages are 8 for 16 and the runs 2
   for 4, because they only confirm. `plan --random 16 --runs 4` gives
   the full rule.
4. **The capture is triggered** by the line's first change, on tile 0,
   group 3, ui4. The recordings file says `"origin": "trigger"`: cycle 0
   of a recording is its first change.
5. **The pad in the recordings file is the pad to speak on**, uo5 (21),
   not ui4 where the signal was heard. The learner drives the pad the
   file names (LEARN.md 5), and uo5 is the pad the AD3 records and the
   jumper brings back.
6. **Tile 2 speaks** and the program must fit 256 words, as on the chip
   as built (LEARN.md 12, item 4), although every tile of the FPGA build
   has 512.
7. **One start for all six messages**: they are in the inbox when the
   program starts, as in LEARN.md 7's trials. The AD3's recording starts
   after the chip's reset, so that the reset's own fall of uo5 is not in
   it.
8. **No `--lead-in` any more.** Until 2026-12-24 `learn` had a stopgap
   that wrote the pad's start into the recordings, for a learner that did
   not set the pad's idle level itself. The learner now does, and the
   option is gone (section 5).
9. **`docs/FACTS.md` is not edited here.** One outside fact is new: the
   option names of sigrok's `uart` decoder (`baudrate`, `data_bits`,
   `parity`, `stop_bits`), read from `sigrok-cli -P uart --show` with the
   pinned decoders on 2026-12-24 and exercised by
   `test_sigrok_judges_the_signal_and_only_it`. It needs a FACTS row.
