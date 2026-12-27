# The bench video: the shots (F-013 b)

**Status, 2026-12-26.** This is the shot plan written before the bench evening, kept as written. What was filmed is two videos: the hardware validation (seven tests: shots 3 as `lin` and `midi`, 5, 7 and 8, with the crossbar delay and BENCH 8.6's five protocols) and the protocol sweep (BENCH 8.10, 60 of 60 on its fourth take). **Not filmed and not run on the board: shot 1 (8.3), shot 4 (8.5's LED version) and BENCH 8.2.** Shot 9 (8.12, the USB keyboard) was run on 2026-12-27, not filmed: fail at 00:51 on the harness (FACTORY_LOG FB-064), pass at 00:57. Shot 2 (8.4) was run on 2026-12-26, not filmed: fail at 16:44 on the harness (FACTORY_LOG FB-061), pass at 18:13. Shot 6 (8.7) was rehearsed on the board, not filmed. In shots 5 and 7 as filmed, the melody's plan has no buzzer tone, so the buzzer was silent and its line was not judged (the MIDI was). Results: `docs/BENCH.md` 8.9 and `docs/bench_1225.md`.

The shots for Ahan to film at the bench evening of 2026-12-25 or 12-26
(`docs/BENCH.md` section 8). Each shot is one run of that evening, with
its command, what to point the camera at and how long to keep filming.
BENCH.md has the full steps and the expected lines; this file only says
what to film. Every shot has been run first on the golden model (the test
named in BENCH.md for it).

**Your own melody only.** Nothing filmed plays the bought song or its
audio (D-060). Shots 5, 6 and 7 use the MIDI file you put in the project
folder (`YOURFILE.mid` below), planned beforehand by the session.

**Two cameras, every shot.** The phone on a stand over the Dock (the OLED,
the LED stick and the buzzer in frame), and a screen recording of the Mac
(QuickTime Player > File > New Screen Recording) for the terminal and any
picture beside it. Start both before the command, stop both after its
last line. Say the shot's number aloud at the start of each take: it
makes the edit easy.

## The shots, in the order they are filmed

The evening's order (BENCH.md 8.2 to 8.8, then 8.11 and 8.12) decides the
filming order. The order for the edit is at the end.

| Shot | BENCH | What | Film for |
|---|---|---|---|
| 1 | 8.3 | the LED margin sweep | about 8 min (the whole sweep); the edit keeps about 40 s |
| 2 | 8.4 | the OLED record and replay | about 3 min (steps 1 to 3) |
| 3 | 8.5 | fault injection on a live signal, the AD3 trace beside it | about 3 min |
| 4 | 8.5 | the flipped bit you can see: one LED changes colour (**the first shot of the edit**) | about 30 s |
| 5 | 8.5 | your melody as MIDI, one note changed in flight | the melody's length plus about 40 s |
| 6 | 8.7 | the GarageBand shot: the song file sent core to core over a wire, GarageBand plays the file that arrived, the buzzer plays live from the chip; then the proof clip, W4 out | about 70 s, then about 15 s |
| 7 | 8.8 | three cores at once | about 1 min |
| 8 | 8.11 | the real devices from three tiles at once: the OLED's text, the stick's colours, the buzzer's tone | about 1 min |
| 9 | 8.12 | Keyer types on the Mac as a USB keyboard; Caps Lock both ways | about 2 min |

### Shot 1: the LED margin sweep (BENCH 8.3)

```sh
.venv/bin/python tools/bench_rates.py --serial PORT --clock 50e6 --build "BUILD" ws
```
**Camera:** the phone close on the stick (the first 4 LEDs fill the
frame); the screen recording on the terminal, where each step prints the
high time it is trying. **What it shows:** the LEDs stay dim blue while
T0H grows, then turn another colour at the step where the stick misreads
a 0 as a 1; then dim white while T1H shrinks, until a 1 is misread.
**How long:** the whole sweep, about 8 minutes with your `y` and `n`
answers. Keep the take going through both sweeps.

### Shot 2: the OLED record and replay (BENCH 8.4)

The best shot of the evening.
```sh
(bash tools/wf_capture.sh replay_rec 40 1000000 > captures/replay_rec.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_replay.py --serial PORT --clock 50e6 record "REPLAYED BY KEYER"
```
then pull the OLED's VCC at J4-1, count two, plug it back, then
```sh
(bash tools/wf_capture.sh replay_rep 40 1000000 > captures/replay_rep.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_replay.py --serial PORT --clock 50e6 replay
```
**Camera:** the phone on the display the whole time, your hand pulling
the wire in frame; the screen recording on the terminal (`record: 89
writes`, then `replayed 89 recordings, no underrun`). **What it shows:**
the text appears, the display goes dark with the power, and the text comes
back from the replay with no firmware running. **How long:** one take
from the first command to the replay's last line, about 3 minutes; the
edit keeps the dark display and its return.

### Shot 3: fault injection on a live signal (BENCH 8.5)

Three parts, one take each.

**3a, the recorded runs** (the result):
```sh
.venv/bin/python tools/bench_faults.py lin --serial PORT --build "BUILD"
```
```sh
.venv/bin/python tools/bench_faults.py midi --serial PORT --build "BUILD"
```
About 20 s each. **Camera:** the screen recording on the terminal; the
`board:` line is the shot (`caught` for lin, `silent` for midi).

**3b, the trace beside it** (no board):
```sh
.venv/bin/python tools/trace_svg.py captures/wf/fault_lin.csv -o captures/bench/fault_lin.svg --ch 6=uo5 --ch 3=clean --ch 5=flipped --from-edge 3 --at-us 2137.6 --span-us 600 --diff 3,5 --title "lin: tile 1 flips one bit"
```
```sh
open captures/bench/fault_lin.svg
```
Put the picture beside the terminal of 3a (the lines still on screen)
and record the screen for 10 s. The flipped bit is shaded red; the clean
copy and the flipped copy differ only there.

**3c, the live signal:** the WaveForms app set up once as BENCH 8.5 says
(Logic, DIO 3, 5 and 6, Repeated, 10 MHz, 32 Ki samples, trigger on DIO 6
falling), left open beside the terminal, then
```sh
.venv/bin/python tools/bench_faults.py lin --serial PORT --build "BUILD" --live 20 --every 3
```
**Camera:** the screen recording on both windows; the phone on the Dock
for a few seconds (nothing moves there: the flip is inside the chip).
**What it shows:** every 3 s the chip sends the frame again, tile 1 flips
the same bit, the AD3's trace redraws with the two copies differing in one
bit, and the terminal prints tile 2's own record of it. **How long:** the
20 runs, about 1 minute. Quit WaveForms afterwards.

### Shot 4: the flipped bit you can see (BENCH 8.5, the LED version)

The first shot of the edit (F-016 3). Filmed right after shot 3, once the
stick's DIN wire has moved to J4-6 (BENCH 8.5, the LED version, step 1)
and the check run of its step 2 has passed.
```sh
.venv/bin/python tools/bench_faults.py --ws2812 --serial PORT --build "BUILD" --live 12 --every 2
```
**Camera:** the phone close on the stick, the first 4 LEDs filling the
frame (LEDs 4 to 7 stay dark or as they were; leave them out of frame if
you can). The screen recording on the terminal, with the AD3's trace
beside it if it fits (BENCH 8.5 says how to set WaveForms up for it).
**What it shows:** every 2 s the chip sends the same frame, four LEDs dim
blue. On every second frame a second core inverts the line for 0.4 us, in
the middle of one bit, and a third core records it: LED 2 (the third from
the DIN end) turns red, then back to blue on the next frame. The terminal
prints, per frame, the copies equal or differing once for 20 cycles, and
`LED 2 changes from #000008 dim blue to #800008 red`. **How long:** the
12 frames, about 30 s with the start; the edit keeps two or three blinks.
Then put the wire back (BENCH 8.5 step 4).

### Shot 5: your melody as MIDI, one note changed in flight (BENCH 8.5, the MIDI version)

Filmed after shot 4, once the stick's DIN wire is back on J5-5 (BENCH 8.5
step 4); no wire moves for it.
```sh
.venv/bin/python tools/bench_faults.py --midi YOURFILE.mid --serial PORT --build "BUILD"
```
**Camera:** the screen recording on the terminal, the whole run; the
phone over the Dock while the melody plays (the buzzer and the stick).
**What it shows:** one core sends your melody as MIDI; the line passes
through the chip's crossbar to two pins, and a second core inverts one
bit on one of them for 32 us: the key of the melody's first note. A third
core records both copies. The terminal prints what sigrok reads on each
copy, the same note with two different keys (`clean copy: ... note = 72
...`, `flipped copy: ... note = 73 ...` for a C5), and `one note changed
..., nothing else`. The buzzer plays the melody as written (it plays from
the plan, not from the MIDI line), so the change is seen in the
terminal, not heard. **How long:** from the command to `saved
captures/bench/midi_flip.json`: the melody's length plus about 40 s (the
model's prediction is reused from the session's run before the
evening). The edit keeps the two `copy` lines and the `board:` line.

### Shot 6: the song file over a wire, then GarageBand and the buzzer together (BENCH 8.7)

```sh
bench 8.7
```
in the filming terminal (`~/keyer/Keyer.command`). Captions must say it
as it is: **Keyer sends the song file from one core to another over a
wire, GarageBand plays the file that arrived, and the buzzer plays live
from the chip.** The only sound from the original file is the buzzer
part, which song.py prepares from it. The file is the first 45 s of
Ahan's own melody (final2.0.mid).

**Camera:** the phone over the Dock (the OLED's SENDING bar, ALL BYTES
MATCH and PLAYING, the stick, the buzzer) and the screen recording
(GarageBand left, the terminal right, placed by the run), both from the
same run: start both, then press Enter, touch nothing until `done`. Keep
the room quiet; the Mac's volume about two thirds, Do Not Disturb on.
**How long:** about 70 s, from Enter to `done` (the first note about 14 s
after Enter). **The proof clip:** the same command with the W4 jumper
out: `error: nothing received on ui7 (0/4671 bytes)`, `not starting
garageband`, NOTHING RECEIVED on the OLED, GarageBand untouched; about
15 s. Put W4 back afterwards.

### Shot 7: three cores at once (BENCH 8.8)

```sh
(bash tools/wf_capture.sh n3_mine 45 500000 > captures/n3_mine.log 2>&1 &); sleep 8; .venv/bin/python tools/bench_multi.py n3 --serial PORT --clock 50e6 YOURFILE.mid --plan-out captures/song/n3_mine_plan.json --seconds 30
```
**Camera:** the phone over the whole Dock: the OLED's text (tile 0), the
stick and the buzzer (tile 2), while tiles 0 and 1 talk CAN on a pin you
cannot see; the screen recording on the terminal for the CAN frames and
`n3 OK`. **How long:** about 45 s, from the command to `n3 OK`.

### Shot 8: the real devices, three tiles at once (BENCH 8.11)

```sh
.venv/bin/python tools/bench_devices.py --serial PORT --build "BUILD"
```
**Camera:** the phone over the whole Dock for run 1 of the two: the
OLED's four lines (tile 0), the stick's four colours, red, green, blue,
white (tile 1), and the buzzer's 1.5 s tone (tile 2), all starting
together; the screen recording on the terminal until `devices OK`.
**What it shows:** one chip driving three different outside devices with
three different protocols at once. The stick and the buzzer answer
nothing on a wire, so this take is their evidence: keep the colours in
focus and the room quiet for the tone. **How long:** the two runs, about
1 minute; the edit keeps run 1's few seconds and the `devices OK` line.

### Shot 9: Keyer as a USB keyboard on the Mac (BENCH 8.12)

```sh
.venv/bin/python tools/bench_usb.py --serial PORT --build "BUILD"
```
Filmed once the U-steps are done, the USB bitstream is loaded and the
command is waiting for the breakout. **Camera:** the screen recording on
TextEdit beside the terminal, from plugging the breakout in to the second
Caps Lock line; the phone on the Dock, the breakout in the hub and the
Mac's keyboard, hands off. **What it shows:** macOS lists Keyer (the
terminal's `macOS lists Keyer` line), then text appears in TextEdit that
nobody types, the middle word in capitals after Keyer presses Caps Lock,
and the terminal prints the Caps Lock light byte the Mac sent back (`02`,
then `00`). **How long:** about 2 minutes; the edit keeps the text
appearing and the two Caps Lock lines. The capture tries after it need
no filming.

## The order for the edit

4 first (the flipped bit you can see, F-016 3), then as Ahan listed
them before: 3 (fault injection: 3c, then 3a's two `board:` lines and
3b's picture), 2 (record and replay), 1 (the LED margin), 7 (three cores
at once), 6 (your melody). Shot 5 (one note of your melody changed) is
new (F-018 2): proposed right after 3, as the same fault injection on
your melody; Ahan places it. Shots 8 and 9 are new (F-019 2): proposed
right after 7, 8 first (three outside devices from one chip, after three
cores at once), then 9 (the Mac takes Keyer for a keyboard) to close the
bench part; Ahan places them. Every number said or shown in the
video is one the run printed, or one in BENCH.md 8.9's results table
after the evening.
