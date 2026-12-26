# The second learner

A second version of the program that learns a protocol by listening to it.
The experiment, its rules, the first learner and its result are in
[LEARN.md](LEARN.md). That result is **8 of 20** and nothing here changes
it: the frozen learner (`tools/keyerlearn.py`, SHA-256 `5eef8544...c47d7a29`)
is used here unchanged, and `tools/test_keyerlearn2.py` checks its hash.

**Nothing on this page is a test result.** Every protocol below is
practice material: I looked at its recordings, and at what the learner
did with them, while writing the learner. A score on practice material
says what the program can do, not what it will do on a protocol nobody
has shown it. Section 5 is the plan for a test that could say that; it
has not been run.

## 1. What is practised on

`tools/learn2_practice.py` runs 149 cases, each as the experiment ran
them: record with the development seeds, run the learner as a separate
process that sees only the recordings, then judge the program it wrote
on one tile of the model with three fresh trials.

| group | cases | note |
|---|---|---|
| `uart` and the made-up speakers of the first learner's development | 99 | `synth_*` |
| the development protocols of LEARN.md | 38 | |
| the drawn protocols that failed the first test | 12 | `arm_etmv3`, `tlc5620`, `dcf77`, `sbus_futaba`, `sipi`, `graycode`, `ir_nec`, `em4305`, `rc_encode`, `spdif`, `morse`, `t55xx` |

- The 8 protocols that passed the first test are never run here; the
  script refuses their names. So this page cannot say whether the second
  learner still learns them. It should, because it starts by running the
  first learner and nearly always keeps its answer (section 2), but that
  is an argument, not a measurement.
- "The eight open development cases" are, as I read it, the eight cases
  the first learner declines on the development side: `synth_serbranch`,
  `synth_stuffend`, `synth_stuffeq`, `synth_toggle`, `xy2_100`, `pjon`,
  `ir_sirc` and `adf435x`. Two more development cases fail in the table
  for a reason no listener could mend: `ltc26x7` and `pjdl` are learned,
  and then judged on a status byte the program must hand to its own host,
  which is not on the wire.
- The script uses the quick recorder and one tile. The first test used
  the full pipeline with a three-tile check. A pass here is therefore a
  little cheaper than a pass there.
- To find out why a case fails I read its recordings, its case file, and
  for some (`rc_encode`, `morse`, `t55xx`, `graycode`, `sipi`) the
  firmware that makes the wave, or part of it. The learner itself sees
  none of that: no protocol name, no table
  of known protocols, no case file.

## 2. How it is built

`tools/keyerlearn2.py` first runs the frozen learner, as it is. If that
declines, the new readings are tried in turn, and each of them must
reproduce every recording before it may answer. If the first learner
learns, its program is the answer, with one exception since round 6: a
shorter program of the "chips" reading that also reproduces every
recording, but sends other messages differently, replaces it.

The new readings are the subject of the rounds below.

## 3. Rounds

### The score so far

| after | passed of 149 | gained | lost |
|---|---|---|---|
| the first learner (before) | 127 | | |
| round 1 | 129 | `sbus_futaba`, `rc_encode` | none |
| round 2 | 130 | `pjon` | none |
| round 3 | 134 | `ir_sirc`, `ir_nec`, `t55xx`, `synth_toggle` | none |
| round 4 | 136 | `synth_stuffend`, `synth_stuffeq` | none |
| round 5 | 138 | `sipi`, `adf435x` | none |
| round 6 | 139 | `dcf77` | none |
| round 7 | 140 | `morse` | none |
| round 8 | 141 | `tlc5620` | none |
| round 9 | 142 | `graycode` | none |
| round 10 | 143 | `synth_serbranch` | none |
| round 11 | 143 | none (sums; see below) | none |
| round 12 | 143 | none (a correction; see below) | none |
| round 13 | 143 | none (see below) | none |

Of the 22 cases that fail at the start, 8 are the open development cases,
2 are the status-byte cases and 12 are the failures of the first test.

### Round 1: the wave as chips on one grid

**The class.** The first learner explains a wave change by change, and
writes a program change by change. A long frame of odd-sized fields then
costs more words than the tile has (`sbus_futaba`: 16 values of 11 bits
in 23 framed bytes, programs of 271 to 436 words for a tile of 256) or
more registers than a thread has (`rc_encode`: every bit sent as a
three-chip symbol, the word sent several times).

**What changed.** The second learner exists: a new reading, "chips".

- The wave of all pins is cut on one time grid. By linear algebra over
  all recordings it finds the smallest repeating cell of chips that
  depends on few bits. A start and stop bit, a parity bit, a pulse code
  and a two-level code are all the same thing to it.
- What is left is the payload. Every bit of it is an XOR of message bits,
  or part of a check over the bits before it: a parity over a stretch, or
  a CRC of 3 to 32 bits found from how the bits act, not from a list.
- The program is written the other way round from the first learner's: one
  shared routine that sends a bit, and a script of short runs of payload
  bits. Repeated text in the script becomes a counted loop. So its size
  grows with the irregularity of the format, not with the length of the
  wave.
- Several programs are written for each reading (low or high bit first,
  complemented or not) and the smallest one that reproduces every
  recording is taken.

**Score.** 127 before, 129 after. Gained `sbus_futaba` (79 words) and
`rc_encode` (119 words). Nothing that passed before fails.

**What still fails, and why.**

| case | why |
|---|---|
| `dcf77` | The first learner learns it, with one parity bit wrong in some messages, and its answer is taken without a second look. The new reading alone learns it right (71 words, three trials passed), but it is never asked. |
| `pjon` | 32 check bits that are a CRC-8 and a CRC-32 over the same bytes, and steps of unequal length: not modelled yet. |
| `sipi` | A 16-bit check sent 6 slots a bit; there is no time to work it out while sending. |
| `ir_sirc`, `ir_nec`, `t55xx` | A bit sets how long a pulse or a pause lasts, so the bits after it have no fixed place on a grid. All three are bursts of a carrier. |
| `synth_toggle` | One bit changes from message to message: the wave depends on what was sent before. |
| `synth_stuffend`, `synth_stuffeq` | Bit stuffing moves the bits. |
| `synth_serbranch` | The pause before a character depends on the data in no pattern found. |
| `adf435x` | The first bit of a word is always 0, so its setup is only seen between two messages. |
| `tlc5620` | A pulse is there or not depending on a bit; the length of the wave depends on the data. |
| `graycode` | A byte is a number of steps, not a row of bits. |
| `morse` | The code of a sign comes from a table. |
| `arm_etmv3` | Packets whose form depends on the values in them. |
| `xy2_100`, `spdif` | The line never stops; the message starts anywhere in a running stream. |
| `em4305` | No run fits the listener's memory, so there is nothing to learn from. |
| `ltc26x7`, `pjdl` | Learned; fail on a status byte that is not on the wire (section 1). |

### Round 2: check fields sent in other ways, and steps of unequal length

**The class.** `pjon` sends a CRC-8 over its header and a CRC-32 over
everything, in frames whose start is longer than their bits, from a
sender whose step lengths wobble by 2 to 4 cycles.

**What changed.**

- The wave is also cut without a grid: at the instants where any
  recording changes. Steps that are close are given one length.
- Several checks in one message, each with its own stretch and register.
  Checks may overlap (the CRC-32 covers the CRC-8).
- A check may be sent highest power first, lowest first, last byte first,
  or with the bits of each byte turned round.
- When registers run short, the bit just sent is read back from the pin
  in the place of a copy.

**Score.** 129 before, 130 after. Gained `pjon` (112 words). Nothing that
passed before fails. 18 tests on made-up formats pass.

**What still fails.** The table of round 1, without `pjon`.

### Round 3: a bit sets how long something lasts

**The class.** In `ir_sirc`, `ir_nec` and `t55xx` a bit sets the length
of a pulse or a pause, so every bit after it is somewhere else and no
grid of chips fits. All three are bursts of a carrier. `synth_toggle` is
of the same kind without a carrier, and one of its bits changes from
message to message.

**What changed.** A second new reading, "events".

- A carrier is recognised by its pulses: one width, one period, in
  bursts. A burst is then one event with a number of pulses.
- The wave becomes a row of events, the same row in every recording.
  Two things may differ: the pause before an event, and the pulses in a
  burst. Where one takes two or four lengths it is one or two bits. The
  search for a repeating cell, the payload, the checks and the program
  are those of round 1.
- A longer pause before the first bit is split off as a step of its own.
- A carrier that still runs at the end of a recording is kept running
  until the next message (`t55xx`).
- The messages of a longer recording are taken apart, and the number of
  messages sent before is one more byte that the payload may depend on.
  That covers a toggle bit and a counter.

**Score.** 130 before, 134 after. Gained `ir_sirc` (41 words), `ir_nec`
(51), `t55xx` (51) and `synth_toggle` (38). Nothing that passed before
fails. 22 tests on made-up formats pass.

`ir_nec` is learned from 29 of its 45 runs; the other 16 do not fit the
listener's memory. No run holds two messages, so the pause between two
messages was never heard, and its judge sends one message only. The
program's pause there is whatever its code takes.

**What still fails.** `synth_serbranch`, `synth_stuffend`,
`synth_stuffeq`, `adf435x`, `arm_etmv3`, `tlc5620`, `dcf77`, `sipi`,
`graycode`, `em4305`, `spdif`, `morse`, `xy2_100`, `ltc26x7`, `pjdl`, for
the reasons in round 1's table.

### Round 4: stuffed bits

**The class.** A sender that puts in an extra bit after a run of equal
ones (`synth_stuffend`, `synth_stuffeq`; CAN, USB and HDLC do it). The
first learner names the rule and gives up, because every later bit moves.

**What changed.** A third new reading, "stuffed", for one line or two
that are each other's complement.

- It tries every rule "after n bits at one level" and "after n equal
  levels", n from 2 to 8, takes the extra bits out, and keeps a rule only
  if all recordings then have one length and one ending.
- What is left goes through the search for payload and checks of round 1,
  so a CRC under the stuffing is found. A payload bit may also say
  whether the level stays or turns, as on USB.
- The routine that sends a bit counts the run and puts the extra bit in.
- It learns that an extra bit, or the ending, comes a few cycles sooner
  after its tick than the other bits do, and does the same.

**Score.** 134 before, 136 after. Gained `synth_stuffend` (30 words) and
`synth_stuffeq` (46). Nothing that passed before fails. 25 tests on
made-up formats pass, one of them only after I allowed it more: the
first change of a message now comes sooner, up to 5 cycles against the
rest where 3 were allowed. The next round mends that.

**What still fails.** `synth_serbranch`, `adf435x`, `arm_etmv3`,
`tlc5620`, `dcf77`, `sipi`, `graycode`, `em4305`, `spdif`, `morse`,
`xy2_100`, `ltc26x7`, `pjdl`, for the reasons in round 1's table.

### Round 5: lines that leave little time

**The class.** Formats the readings so far explain, for which the program
comes too late or starts at the wrong place: a check that must go out a
few slots after the last bit it covers (`sipi`, 6 slots a bit), and a
message whose first bit is always 0, so that it begins before its first
change (`adf435x`).

**What changed.**

- A second kind of program for fast lines: the whole message is taken
  into registers and its check is worked out before the first bit goes
  out. It begins later than the device and holds no more than the
  registers do.
- The time grid is found from the period most steps share, so a pause of
  another length no longer gives a grid that is too fine. The wave may
  begin a chip or more before its first change, and a data line may stay
  where the last bit left it.
- If the pause between two messages is too short for the usual program,
  one that sends its first bit without the wait before it is tried. A
  program may take up to 12 slots longer between messages than the
  device; the judge decides whether that matters.
- The first change of a message comes on the tick, no longer one slot
  before it.

**Score.** 136 before, 138 after. Gained `sipi` (243 words) and
`adf435x` (44). Nothing that passed before fails. The first full table of
this round did lose a case, `synth_toggle`: the slot added before the
first change was also added to waves read as events, which do not need
it. I took it out there and ran the whole table again; the figures here
are from that second run.

`sipi` starts its frame 380 cycles later than the device does. The judge
allows it, because the format does not say how soon a frame must follow
the bytes. A judge that did would fail it.

**What still fails.** `synth_serbranch`, `arm_etmv3`, `tlc5620`,
`dcf77`, `graycode`, `em4305`, `spdif`, `morse`, `xy2_100`, `ltc26x7`,
`pjdl`.

### Round 6: a second look at the first learner's answer

**The class.** The first learner learns a format, but wrongly in a part
that the recordings do not test hard. `dcf77` is the one practice case:
its program has a parity bit wrong in some messages.

**What changed.** After the first learner has answered, the "chips"
reading is tried as well, for at most 150 seconds. If it also reproduces
every recording, both programs are run on 24 messages put together from
byte values that were heard. If they send any of them differently, at
most one of the two is right, and the recordings do not say which. The
shorter program is then taken, as the simpler account of the same
recordings. If they agree, the first learner's program stays.

This ends the promise of round 1 that whatever the first learner learns
stays as it is. Section 2 now says so. The table is the evidence that it
does no harm on practice cases; on new ones it could.

**Score.** 138 before, 139 after. Gained `dcf77` (72 words; the first
learner's program has 230). Nothing that passed before fails.

**What still fails.** `synth_serbranch`, `arm_etmv3`, `tlc5620`,
`graycode`, `em4305`, `spdif`, `morse`, `xy2_100`, `ltc26x7`, `pjdl`.

### Round 7: signs from a table

**The class.** A byte that is sent as a sign no rule ties to its bits:
Morse code, and any other code that is a list.

**What changed.** A new reading, "table", for one line. The wave is cut
where the line rests longer than it ever does within a sign. If every
sign is a function of one message byte, in order, and equal bytes have
equal signs, the list of byte and sign is what was learned. The program
looks each byte up and sends its sign as marks of two lengths, or chip
by chip. It works each rest length out by trying them all.

A byte that was never heard cannot be in the list. The program sends
nothing for it, and the description lists the bytes it knows.

**Score.** 139 before, 140 after. Gained `morse` (158 words, 49 signs).
Nothing that passed before fails.

**What still fails.** `synth_serbranch`, `arm_etmv3`, `tlc5620`,
`graycode`, `em4305`, `spdif`, `xy2_100`, `ltc26x7`, `pjdl`.

### Round 8: a pulse that is there or not

**The class.** A pulse outside the row of bits that one message bit
switches on (`tlc5620`: the load pulse after a write). Without it the
message is shorter and the next one comes sooner.

**What changed.** In the "chips" reading, up to four stretches outside
the repeating cells may hang on one payload bit. If the last thing in a
message is such a pulse, a second program is tried that ends the message
there when the pulse is absent, with both ways out of equal length.

**Score.** 140 before, 141 after. Gained `tlc5620` (58 words). Nothing
that passed before fails.

**What still fails.** `synth_serbranch`, `arm_etmv3`, `graycode`,
`em4305`, `spdif`, `xy2_100`, `ltc26x7`, `pjdl`.

### Round 9: a byte that says how often

**The class.** The value of a byte is a number of steps, not a row of
bits (`graycode`: a shaft encoder that turns by that many steps).

**What changed.** A new reading, "steps". The number of changes in a
recording must be the sum of the bytes, read as plain numbers, as two's
complement or as sign and size. Then either one line gives that many
pulses, or two lines change in turn, one leading for a positive number
and the other for a negative one.

**Score.** 141 before, 142 after. Gained `graycode` (36 words). Nothing
that passed before fails.

**What still fails.** `synth_serbranch`, `arm_etmv3`, `em4305`, `spdif`,
`xy2_100`, `ltc26x7`, `pjdl`.

### Round 10: a pause that depends on the byte

**The class.** A sender without a timer, whose loop takes one branch for
a 1 and another for a 0. The bits are even, but the pause before each
character grows by a few cycles for each one in it (`synth_serbranch`).

**What changed.** A new reading, "paced", for characters with a start
bit on one line: it measures the pause before each character, checks
that it is set by the number of ones alone, and writes a program that
counts them the same way before it starts the timer.

**Score.** 142 before, 143 after. Gained `synth_serbranch` (28 words).
Nothing that passed before fails. All eight open development cases but
`xy2_100` are now learned.

### Round 11: arithmetic sums

**The class.** A check that is a sum of bytes, not a remainder, in a
format only the "chips" reading explains. No practice case fails for
this: the first learner knows such sums, and its programs fit wherever
practice has one. I saw the gap while writing the plan in section 5, and
a sum is among the commonest checks there are.

**What changed.** In the "chips" and "events" readings, 8 or 16 payload
bits may be a constant plus or minus the sum of neighbouring message
bytes, in any order of bits and halves. The program adds each byte up as
it takes it from the inbox.

**Score.** 143 before, 143 after. Nothing gained in practice, nothing
lost. The evidence that it works is five tests on made-up formats: a sum
with a constant, a sum that brings the total to zero and a 16-bit sum in
framed characters, one high bit first in a two-level code, and a table
that is no sum and is refused.

### Round 12: what new messages showed

**The class.** Every table above uses the same recordings. To see how
much of the gain hangs on them, I recorded the 16 cases gained in rounds
1 to 10 again with other random messages
(`tools/learn2_practice.py --seed dev2`) and gave them to the learner of
round 11. 13 passed.

- `synth_stuffend` and `synth_stuffeq` were declined. The "stuffed"
  reading of round 4 stopped with an error when a message ends in bits
  that leave the line at rest, and took the right explanation down with
  it. No practice recording has such a message.
- `adf435x` was learned, and one trial in three failed. Its data line
  goes back to 0 before a message that follows one ending in a 1. None
  of the four recordings with several messages has a message ending in a
  1 before another, so nothing shows it, and both learners leave the
  line where it was.

**What changed.** The error is corrected. A test that fails without the
correction covers it. `adf435x` I left alone: the recordings do not hold
the answer. The first test's recorder made more of them than the quick
one used here.

**Score.** 143 before, 143 after, on the usual recordings. Nothing lost.

### Round 13: the closest program, not the shortest

**The class.** Two readings explain the same recordings, and the shorter
program is the wrong one. All 149 cases on the new messages of round 12
gave 141: `synth_stuffeq` was learned with the bit after the payload
counted into it. That program has one word less than the right one, and
is 6 cycles off in 2 of 78 changes, which the learner allowed.

**What changed.** If the shortest program that reproduces the recordings
is more than 2 cycles off somewhere, up to 12 others are tried and the
closest is taken.

**Score.** 143 before, 143 after on the usual recordings, with the same
program sizes everywhere. On the new messages 141 before, 142 after.
Nothing lost on either.

## 4. Where it stands

| | passed of 149 |
|---|---|
| the first learner, usual recordings | 127 |
| the second learner, usual recordings | **143** |
| the second learner, recordings and trials with new messages (`--seed dev2`) | **142** |
| the second learner, labels shuffled (LEARN.md 8) | 0: it declined all 149 |

- The new messages are no longer new: rounds 12 and 13 mend what they
  showed. Before that, the learner of round 12 passed 141 on them, and
  the learner of round 11 13 of the 16 gained cases.
- The shuffled-label control was run on the learner of round 12. Round
  13 changes only which of several programs is taken, so it cannot turn
  a declined case into a learned one.
- In every table each program of a real protocol that passed was also run
  with one changed message, which the judge had to reject. None slipped
  through.
- Of the 12 that failed the first test, nine pass here: `tlc5620`,
  `dcf77`, `sbus_futaba`, `sipi`, `graycode`, `ir_nec`, `rc_encode`,
  `morse` and `t55xx`. Of the eight open development cases, seven do.
- Not checked: the full recorder, and the three-tile RTL replay on
  GitHub. Both belong to a test, and a pass here is a little cheaper for
  it.

**What still fails, and why I stop there.**

| case | why |
|---|---|
| `xy2_100` | Frames without a break, each repeated until the next message, on two data lines at once. The program would have to send from two registers together and keep the message to send it again. |
| `spdif` | A stream without a break in which every level depends on the one before, with about five instructions for each half bit. |
| `arm_etmv3` | Packets whose form depends on what is in them. |
| `em4305` | No run fits the listener's memory. That is a matter of the recorder, not of the learner. |
| `ltc26x7`, `pjdl` | Learned. Judged on a status byte that is not on the wire. |
| `adf435x`, new messages only | The four recordings of several messages never show the case that matters (round 12). |

The first three could be built, each at the cost of a reading that fits
it and, as far as I can see, little else.

## 5. The plan for a fair second test

Nothing in this section has been run. Whether and when to run it is
Ahan's decision. The first test's result (8 of 20, LEARN.md) stands
whatever a second one gives.

**Why the first pool cannot be used again.** All 58 protocols of it are
spent: 38 were development protocols, 12 failed the first test and are
practice here, and 8 passed it, so a learner that begins by running the
first one would very likely pass them again. A fair test needs protocols
that neither learner was developed on.

**The pool.** Two are possible. I recommend the first.

1. *New one-way protocols.* At least 40 formats a chip sends without
   being answered, none of them among the 109 judges, each with a primary
   source in `docs/FACTS_PROTOCOLS.md`. For each a sender in Keyer
   assembly and a judge are written by sessions that have not opened
   `tools/keyerlearn*.py`, this page or LEARN.md's results. The list of
   names is fixed and pushed before any of them is written, so that a
   hard one cannot be dropped quietly. This asks the same question as the
   first test, of other protocols. It costs 40 senders and judges.
2. *The judges with a device that answers.* By the rule of LEARN.md 3
   with "no line model" turned into "a line model", 43 of the 109 judges
   qualify, and their judges exist. But the learner only ever sends. It
   cannot wait for an answer or act on one, so this asks another and
   harder question.

In both cases a protocol is left out if it is `uart`, one of the 58, or
another form of one of them at a different clock or pinout.

**The order of events.**

1. The learner is frozen: `tools/keyerlearn2.py` and
   `tools/keyerlearn.py` are committed, with their SHA-256 in the page of
   the test. No change to either after that.
2. The pool, the rule, the pass rule, the seeds' tag, the prediction
   below and the number of a drand round at least one hour ahead are
   pushed. GitHub's record of the push is the proof of the order.
3. The round's randomness R orders the pool by SHA-256 of
   `keyer-learn2|R|id`. The first 20 are the test. The tag differs from
   the first test's, so no key and no seed repeats.
4. The recordings are made with the full recorder (not the quick one of
   this page), the learner runs apart from the repository, and each
   program faces three trials with fresh messages. A protocol passes if
   all three pass. One run, no second try, no change between.
5. The three-tile check on GitHub and the controls of LEARN.md 8
   (shuffled labels, wrong program, the judge accepts the original) are
   made as in the first test.
6. The frozen first learner is run on the same 20 recordings. The
   difference between the two is the measure of this page's work. The
   first test's 8 of 20 is not, because its protocols were others.
7. All 20 are reported, passed or not, with the reason for each failure.

**The prediction, written before any draw.** For pool 1: **10 of 20
pass** (between 7 and 13 would not surprise), and the first learner
passes 7 of the same 20. For pool 2: 4 of 20 (between 1 and 7).

Reason. On practice the second learner went from 127 to 143 of 149,
and learned nine of the 12 that failed the first test. That is not a
forecast. Each of those was gained by a change made while looking at
that very case, and several of the changes (a table of signs, counted
steps, a pause set by the ones in a byte) were made for one case each.
Other messages alone made 3 of the 16 gained cases fail (round 12). On
protocols nobody looked at, what should carry over is the "chips" reading
with its search for checks, and the "events" reading, because many
formats are rows of bits with a frame and a check. The first learner
passed 8 of 20, and seven of the other twelve (`tlc5620`, `dcf77`,
`sbus_futaba`, `sipi`, `ir_nec`, `rc_encode`, `t55xx`) are of a kind
those two readings explain. If half of such cases are learned when
nobody has looked at them, that is three or four more than the first
learner gets. A new pool may be a little harder for both, so 7 and 10.

What I expect to fail: frames that go on without a break (`xy2_100`,
`spdif`), packets whose form depends on what is in them (`arm_etmv3`),
bits only a few instructions long, checks of a kind neither learner
knows, and recordings that do not fit the capture memory (`em4305`).
